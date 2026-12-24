import json
import shutil
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from core.family import FAMILIES, ConfigError
from core.project import PROJECTS, available_projects, load_project, offered_projects, run_project, source_files
from modules.m4_concepts.nl_editor import parse_parameter_instruction
from orchestrator import hash_files
from schemas.pipeline import ConceptParameters
from workbench.basis_view import basis_choices
from workbench.project_view import project_view

SEAT = PROJECTS / "seat_riser" / "project.yaml"
REFERENCE = Path(__file__).resolve().parents[1] / "baseline" / "general" / "concepts.json"


class TestProjectLoader(unittest.TestCase):
    def edited(self, old: str, new: str) -> Path:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        text = SEAT.read_text(encoding="utf-8")
        self.assertIn(old, text)
        file = folder / "project.yaml"
        file.write_text(text.replace(old, new, 1), encoding="utf-8")
        return file

    def test_a_run_is_matched_to_its_project_by_file_or_id(self):
        with tempfile.TemporaryDirectory() as folder:
            manifest = Path(folder) / "run_manifest.json"
            for saved, expected in (({"project": {"id": "equipment_bracket"}}, "equipment_bracket"),
                                    ({"project": {"id": "x", "file": "projects/equipment_bracket/project.yaml"}}, "equipment_bracket"),
                                    ({}, "seat_riser")):
                with self.subTest(saved=saved):
                    manifest.write_text(json.dumps(saved), encoding="utf-8")
                    self.assertEqual(run_project(Path(folder)).id, expected)

    def test_one_broken_project_does_not_hide_the_others(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copytree(PROJECTS / "seat_riser", root / "seat_riser")
            shutil.copytree(PROJECTS / "seat_riser", root / "copied")
            shutil.copytree(PROJECTS / "seat_riser", root / "typo")
            (root / "typo" / "project.yaml").write_text("id: [typo", encoding="utf-8")
            projects, problems = available_projects(root)
        self.assertEqual([project.id for project in projects], ["seat_riser"])
        self.assertEqual(sorted(problems), ["copied", "typo"])
        self.assertIn("id", problems["copied"])

    def test_a_test_only_project_loads_but_is_not_offered(self):
        self.assertIn("equipment_bracket", [project.id for project in available_projects()[0]])
        self.assertEqual([project.id for project in offered_projects()[0]], ["seat_riser"])
        self.assertEqual([item["label"] for item in basis_choices(Path("no-such-folder"))], ["Driver-seat riser foot"])

    def test_default_project_keeps_the_five_reference_concepts(self):
        reference = [item["artifact"]["parameters"] for item in json.loads(REFERENCE.read_text(encoding="utf-8"))["m4"]]
        project = load_project()
        self.assertEqual(project.id, "seat_riser")
        self.assertEqual([item.model_dump() for item in project.concepts()[:5]], reference)
        self.assertEqual([list(item.model_dump()) for item in project.concepts()[:5]], [list(item) for item in reference])
        self.assertEqual(project.with_saved_inputs().reference_concept().concept_id, "C5_gusseted_L_2p8")

    def test_out_of_range_dimension_names_the_parameter_and_its_range(self):
        values = load_project().reference_concept().model_dump()
        with self.assertRaisesRegex(ConfigError, r"thickness_mm = 3.3 mm .*2 to 3.2 mm"):
            load_project().concept({**values, "thickness_mm": 3.3})
        with self.assertRaisesRegex(ConfigError, r"height_mm = 101 mm .*100 mm"):
            load_project().concept({**values, "height_mm": 101})
        with self.assertRaisesRegex(ConfigError, "foot_position"):
            load_project().concept({**values, "foot_position": "middle"})
        for bad in (float("nan"), True, "3"):
            with self.assertRaisesRegex(ConfigError, "finite number"):
                load_project().concept({**values, "thickness_mm": bad})
        # A concept built without a project still meets the pack's own range.
        with self.assertRaisesRegex(ValidationError, "thickness_mm"):
            ConceptParameters.model_validate({**values, "thickness_mm": 3.3})

    def test_unknown_template_parameter_and_missing_file_raise_clear_errors(self):
        values = load_project().reference_concept().model_dump()
        with self.assertRaisesRegex(ConfigError, "Unknown template 'cast_block'"):
            load_project().concept({**values, "template_name": "cast_block"})
        with self.assertRaisesRegex(ConfigError, "no parameter wall_mm"):
            load_project().concept({**values, "wall_mm": 2.0})
        with self.assertRaisesRegex(ConfigError, "Project file not found"):
            load_project(PROJECTS / "no_such_part")
        with self.assertRaisesRegex(ConfigError, "file not found.*nowhere.json"):
            load_project(self.edited("inputs/srb_req_001.json", "inputs/nowhere.json"))

    def test_misspelled_key_names_the_key_and_file(self):
        with self.assertRaisesRegex(ConfigError, r"project\.yaml: .*concept_gruop: unknown key"):
            load_project(self.edited("concept_group:", "concept_gruop:"))
        with self.assertRaisesRegex(ConfigError, r"parameters\.height_mm\.maximum: unknown key"):
            load_project(self.edited("max: 100.0", "maximum: 100.0"))

    def test_project_written_for_another_pack_version_is_refused(self):
        with self.assertRaisesRegex(ConfigError, "installed pack is 0.2.0"):
            load_project(self.edited("family_version: 0.2.0", "family_version: 9.0.0"))

    def test_editing_a_pack_file_changes_its_recorded_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            packs = Path(directory)
            shutil.copytree(FAMILIES / "formed_bolted_bracket", packs / "formed_bolted_bracket",
                            ignore=shutil.ignore_patterns("__pycache__"))
            project = load_project(SEAT, families=packs)
            before = hash_files(project.input_files())
            pack = packs / "formed_bolted_bracket" / "family.yaml"
            pack.write_text(pack.read_text(encoding="utf-8") + "# edited\n", encoding="utf-8")
            after = hash_files(project.input_files())
            changed = [old["path"] for old, new in zip(before, after) if old != new]
            self.assertEqual([Path(path).name for path in changed], ["family.yaml"])

    def test_saved_inputs_are_the_old_ones_and_a_run_remembers_them(self):
        now = load_project("seat_riser")
        old = now.with_saved_inputs()
        force = lambda project: project.case_force(next(case for case in project.load_cases.cases if case.load_case_id == "LC4"))
        clamp = lambda project: {item.clamp_radius_mm for item in project.spec.interfaces if item.clamp_radius_mm}
        self.assertEqual((force(old), clamp(old), "weld_nut_to_edge" in old.spec.dfm.rules), ((9192.39, 0.0, 9192.39), {12.0}, False))
        # 15 kg at 20 times its weight on four feet: a quarter forward, and the tipping share up.
        inertia = 15.0 * 9.81 * 20.0
        for value, expected in zip(force(now), (9192.39 + inertia / 4, 0.0, 9192.39 + inertia * 300.0 / (2 * 400.0))):
            self.assertAlmostEqual(value, expected, places=6)
        self.assertEqual((clamp(now), now.saved_inputs, old.saved_inputs), ({10.0}, False, True))
        self.assertEqual([item.concept_id for item in now.concepts()][-3:],
                         ["C7_located_L_3p2", "C7b_sloped_L_3p2", "C8_side_plates_3p2"])
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "run_manifest.json").write_text(json.dumps({"project": {"id": "seat_riser", "saved_inputs": True}}), encoding="utf-8")
            self.assertEqual(clamp(run_project(Path(folder))), {12.0})

    def test_every_pipeline_module_is_hashed(self):
        names = {path.as_posix().split("M4-M8-General/")[-1].split("/")[-1] for path in source_files()}
        self.assertTrue({"review.py", "evidence.py", "deck_manifest.py", "working_load.py", "nl_editor.py",
                         "assess.py", "project.py", "family.py", "versions.py", "solve_queue.py"} <= names)

    def test_every_editable_dimension_has_a_slider_range(self):
        # The workbench page cannot draw its panels if one of them is missing.
        for name in ("seat_riser", "equipment_bracket"):
            shown = project_view(load_project(name))
            for template, item in shown["templates"].items():
                missing = [key for key in item["core"] + item["extra"] if key not in shown["dimensions"]]
                self.assertEqual(missing, [], f"{name} / {template}")

    def test_dimension_words_come_from_the_pack_and_the_project(self):
        base = load_project().reference_concept()
        for words, field in (("riser height", "height_mm"), ("track flange", "top_flange_length_mm"),
                             ("gauge", "thickness_mm")):
            value = 3.0 if field == "thickness_mm" else 40.0
            edited, _ = parse_parameter_instruction(base, f"set {words} to {value} mm")
            self.assertEqual(getattr(edited, field), value)


if __name__ == "__main__":
    unittest.main()
