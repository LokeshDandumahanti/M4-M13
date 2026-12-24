import json
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from core.content import fill
from core.family import ConfigError
from core.project import PROJECTS, load_project
from modules.m6_dfmea.dfmea_generator import generate_dfmea
from modules.m6_dfmea.review import propose_review_ratings
from modules.m7_dvp.dvp_generator import generate_dvp_from_spec
from modules.m7_dvp.working_load_test_sheet import working_load_test_sheet
from schemas.pipeline import ConceptArtifact

BASELINE = Path("baseline/c5")


class TestPackContent(unittest.TestCase):
    def project(self, edit=None, name="load_cases.yaml", project_edit=None):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        shutil.copytree(PROJECTS / "seat_riser", folder / "part")
        for file, change in ((name, edit), ("project.yaml", project_edit)):
            if change:
                path = folder / "part" / file
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
                change(data)
                path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return load_project(folder / "part" / "project.yaml")

    def concept(self):
        saved = json.loads((BASELINE / "m4_concepts" / "m4_summary.json").read_text(encoding="utf-8"))
        return ConceptArtifact.model_validate(saved[0]["artifact"])

    def test_c5_failure_modes_and_plan_are_unchanged(self):
        project = load_project().with_saved_inputs()
        rows = generate_dfmea(self.concept(), project=project)     # the weld modes are newer than the saved result
        saved = json.loads((BASELINE / "m6_dfmea" / "C5_gusseted_L_2p8_dfmea.json").read_text(encoding="utf-8"))
        self.assertEqual([row.model_dump() for row in rows], saved)
        plan = generate_dvp_from_spec(project, dfmea_rows=rows, feature_kinds={"bolt_hole", "bend", "flange"})   # no welds in C5
        self.assertEqual((len(rows), len(plan.cae_load_cases), len(plan.physical_tests), len(plan.rtm_links)),
                         (10, 8, 6, 94))

    def test_the_wrong_part_mode_has_a_test_and_no_ratings(self):
        rows = generate_dfmea(self.concept(), feature_kinds={"bend"})
        added = rows[-1]
        self.assertEqual((len(rows), added.item_id, added.linked_dvp_id), (11, "DFMEA-11", "DVP-18-FITUP"))
        self.assertEqual((added.severity, added.occurrence, added.detection, added.action_priority),
                         (None, None, None, "PENDING_REVIEW"))
        self.assertEqual(generate_dvp_from_spec(dfmea_rows=rows).dfmea_links["DFMEA-11"], ["DVP-18-FITUP"])

    def test_weld_and_pressed_modes_and_tests_follow_the_features(self):
        project = load_project("equipment_bracket")
        concept = self.concept()
        for kinds, modes, tests in (({"bend", "weld"}, 11, 6), ({"bend", "pressed"}, 11, 6), ({"bend"}, 8, 5), (None, 14, 7)):
            with self.subTest(kinds=kinds):
                rows = generate_dfmea(concept, project=project, feature_kinds=kinds)
                plan = generate_dvp_from_spec(project, dfmea_rows=rows, feature_kinds=kinds)
                self.assertEqual((len(rows), len(plan.physical_tests)), (modes, tests))
                self.assertEqual(any(test.dvp_id == "EQB-DVP-10-WELD" for test in plan.physical_tests), kinds is None or "weld" in kinds)
                self.assertEqual(any(test.dvp_id == "EQB-DVP-11-PRESSED" for test in plan.physical_tests), kinds is None or "pressed" in kinds)
                self.assertTrue(all(row.severity is row.occurrence is row.detection is None for row in rows))
        self.assertEqual(plan.dfmea_links["EQB-FM-10"], ["EQB-DVP-10-WELD"])
        self.assertEqual(plan.physical_tests[-1].sample_size, 0)
        def no_weld_modes(data):
            data["modes"] = [mode for mode in data["modes"] if not str(mode.get("from", "")).startswith("weld_")]
        without = self.project(no_weld_modes, "failure_modes.yaml")
        for kind, name in (("weld", "welds"), ("pressed", "pressed shapes")):
            with self.assertRaisesRegex(ValueError, f"has {name}, but the project lists no failure mode"):
                generate_dfmea(concept, project=without, feature_kinds={kind})

    def test_the_riser_gets_weld_modes_and_a_weld_test_only_with_structural_welds(self):
        project = load_project()
        for kinds, extra in (({"bend"}, []), ({"bend", "weld"}, ["DFMEA-12", "DFMEA-13", "DFMEA-14"])):
            rows = generate_dfmea(self.concept(), project=project, feature_kinds=kinds)
            plan = generate_dvp_from_spec(project, dfmea_rows=rows, feature_kinds=kinds)
            self.assertEqual([row.item_id for row in rows][11:], extra)
            self.assertTrue(all(row.action_priority == "PENDING_REVIEW" for row in rows[11:]))
            self.assertEqual(any(test.dvp_id == "DVP-20-WELD" for test in plan.physical_tests), bool(extra))

    def test_a_missing_required_case_is_refused(self):
        def drop(data):
            data["must_be_planned"].append("PER_WORK")
            data["cases"].pop(0)
        with self.assertRaisesRegex(ValueError, "without planned evidence.*PER_WORK"):
            generate_dvp_from_spec(self.project(drop))
        with self.assertRaisesRegex(ValueError, "missing load case LC9"):
            generate_dvp_from_spec(self.project(lambda data: data["must_be_planned"].append("LC9")))

    def test_a_link_to_an_unknown_requirement_is_refused(self):
        def unknown(data):
            data["modes"][0]["function_and_req_ids"] = ["SRB-XXX-001"]
        project = self.project(unknown, "failure_modes.yaml")
        with self.assertRaisesRegex(ValueError, "unknown requirements.*SRB-XXX-001"):
            generate_dvp_from_spec(project, dfmea_rows=generate_dfmea(self.concept(), project=project))

    def test_an_unrated_mode_stays_open(self):
        def unrate(data):
            del data["modes"][0]["starting_ratings"], data["modes"][0]["severity"]
        project = self.project(unrate, "failure_modes.yaml")
        row = generate_dfmea(self.concept(), project=project)[0]
        self.assertEqual((row.severity, row.occurrence, row.detection, row.action_priority),
                         (None, None, None, "PENDING_REVIEW"))
        self.assertIsNone(propose_review_ratings(row.model_dump(), project))

    def test_a_pack_mode_starts_without_ratings(self):
        def add(data):
            data["modes"].append({"from": "edge_tear", "item_id": "NEW-1", "function_and_req_ids": ["SRB-MFG-003"],
                                  "failure_effect": "Part comes loose", "linked_dvp_id": "DVP-01-DFM"})
        project = self.project(add, "failure_modes.yaml")
        row = generate_dfmea(self.concept(), project=project)[-1]
        self.assertEqual(row.failure_mode, "Sheet tears from a bolt hole to the edge")
        self.assertIsNone(row.severity)
        for mode in yaml.safe_load((project.family.folder / "failure_modes.yaml").read_text(encoding="utf-8"))["library"].values():
            self.assertFalse({"severity", "starting_ratings"} & mode.keys())
        with self.assertRaisesRegex(ConfigError, "no entry 'rust'"):
            self.project(lambda data: data["modes"].append({"from": "rust"}), "failure_modes.yaml")

    def test_a_project_with_no_crash_cases_runs(self):
        def static_only(data):
            data["must_be_planned"] = []
            data["cases"] = [case for case in data["cases"] if not case["load_case_id"].startswith("LC")]
        plan = generate_dvp_from_spec(self.project(static_only))
        self.assertEqual(len(plan.cae_load_cases), 4)

    def test_only_declared_fields_fill_a_text(self):
        project = load_project()
        self.assertEqual(project.fill("< {material.min_yield_MPa:g} MPa"), "< 355 MPa")
        with self.assertRaises(ConfigError):
            project.fill("{material.no_such_value}")
        for text in ("{material.min_yield_MPa + 1}", "{0}", "{material!r}", "{", "}"):
            with self.assertRaises(ConfigError):
                fill(text, project.lookup)

    def test_a_load_at_the_carried_mass_adds_its_moment(self):
        def offset(data):
            mass = data["carried_mass"]
            del mass["height_mm"]
            mass["offset_mm"] = "assumptions.A17.rear_xyz_mm"
        def at_mass(data):
            data["cases"][0]["applied_at"] = "carried_mass"
        project = self.project(at_mass, project_edit=offset)
        x, y, z = project.lookup("assumptions.A17.rear_xyz_mm")
        case = generate_dvp_from_spec(project).cae_load_cases[0]
        self.assertEqual(case.force_vector_N, (0.0, 0.0, -250.0))
        self.assertAlmostEqual(case.moment_vector_Nm[0], -y * 250.0 / 1000.0)
        self.assertAlmostEqual(case.moment_vector_Nm[1], x * 250.0 / 1000.0)

    def test_the_test_sheet_needs_an_unloading_case(self):
        plan = json.loads(generate_dvp_from_spec().model_dump_json())
        self.assertIn("SRB-PER-001 • DVP-11-UTM-RIG", working_load_test_sheet("run", plan))
        plan["cae_load_cases"] = plan["cae_load_cases"][1:]
        with self.assertRaisesRegex(ValueError, "no working-load rig test"):
            working_load_test_sheet("run", plan)


if __name__ == "__main__":
    unittest.main()
