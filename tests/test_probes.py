import json
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from core.probes import check_probes, probes_of
from core.project import load_project
from modules.m7_dvp.dvp_generator import DvpPackage, generate_dvp_from_spec
from modules.m9_results.assess import assess_dat
from schemas.pipeline import AcceptanceCheck, Probe

FIXTURES = Path(__file__).parent / "fixtures" / "c5_dat"
BASELINE = Path("baseline/c5")


def plan(saved=False) -> dict[str, dict]:
    text = ((BASELINE / "m7_dvp" / "dvp_package.json").read_text(encoding="utf-8") if saved
            else generate_dvp_from_spec().model_dump_json())
    return {case["dvp_id"]: case for case in json.loads(text)["cae_load_cases"]}


class TestProbes(unittest.TestCase):
    def test_saved_c5_output_gives_the_reference_values_from_new_and_old_plans(self):
        report = json.loads((BASELINE / "m9_results" / "m9_report.json").read_text(encoding="utf-8"))
        reference = {case["dvp_id"]: case for case in report["cases"]}
        files = sorted(FIXTURES.glob("*.dat"))
        self.assertEqual(len(files), 4)
        for cases in (plan(), plan(saved=True)):
            for path in files:
                old, new = reference[path.stem], assess_dat(path, cases[path.stem])
                with self.subTest(case=path.stem):
                    self.assertEqual(new.acceptance_outcome, old["acceptance_outcome"])
                    self.assertEqual(new.numeric_units, old["numeric_units"])
                    for name, value in old["numeric_results"].items():
                        self.assertAlmostEqual(new.numeric_results[name], value, places=3)
                    self.assertEqual([(item.metric, item.status) for item in new.criteria],
                                     [(item["metric"], item["status"]) for item in old["criteria"]])

    def test_a_missing_or_incomplete_result_is_never_a_pass(self):
        case = plan()["DVP-04-STIFF-Z"]
        text = (FIXTURES / "DVP-04-STIFF-Z.dat").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "case.dat"
            missing = assess_dat(path, case)
            self.assertEqual((missing.solver_status, missing.acceptance_outcome), ("NOT_RUN", "NOT_EVALUATED"))
            # The displacement of another interface does not answer this probe.
            path.write_text(text.replace("NSET_TRACK_REF", "NSET_OTHER_REF"), encoding="utf-8")
            other = assess_dat(path, case)
            self.assertEqual((other.acceptance_outcome, other.criteria[0].status), ("INCOMPLETE", "NOT_AVAILABLE"))
            self.assertNotIn("vertical_stiffness_kN_mm", other.numeric_results)

    def test_wrong_units_places_and_names_are_refused(self):
        with self.assertRaisesRegex(ValidationError, "its unit is kN/mm, not N/mm"):
            Probe(name="k", kind="stiffness", interface="track", direction="z", unit="N/mm")
        with self.assertRaisesRegex(ValidationError, "needs an interface"):
            Probe(name="u", kind="displacement", direction="z", unit="mm")
        loaded = load_project().interfaces("loaded")
        good = Probe(name="u", kind="displacement", interface="track", direction="z", unit="mm")
        lost = good.model_copy(update={"interface": "roof"})
        with self.assertRaisesRegex(ValueError, "unknown interface 'roof'"):
            check_probes("T-1", [lost], [], loaded, "track_mount_hole")
        for metric, unit, message in (("v", "mm", "names no probe"), ("u", "m", "is in m, its probe in mm")):
            with self.assertRaisesRegex(ValueError, message):
                check_probes("T-1", [good], [AcceptanceCheck(metric=metric, operator="<", limit=1.0, unit=unit)],
                             loaded, "track_mount_hole")

    def test_a_saved_1_0_0_plan_still_loads(self):
        saved = json.loads((BASELINE / "m7_dvp" / "dvp_package.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["schema_version"], "1.0.0")
        package = DvpPackage.model_validate(saved)
        self.assertEqual((package.interfaces, package.cae_load_cases[0].probes), ([], []))
        self.assertIn("residual_displacement_mm", [probe.name for probe in probes_of(saved["cae_load_cases"][0])])

    def test_a_new_plan_lists_interfaces_and_probes(self):
        package = generate_dvp_from_spec()
        self.assertEqual(package.schema_version, "1.1.0")
        self.assertEqual([item.id for item in package.interfaces][:3], ["track", "floor", "floor_pad"])
        for case in package.cae_load_cases:
            self.assertTrue({check.metric for check in case.acceptance_checks} <= {probe.name for probe in case.probes})


if __name__ == "__main__":
    unittest.main()
