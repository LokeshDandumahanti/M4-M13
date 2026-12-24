import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.m7_dvp.dvp_generator import generate_dvp_from_spec
from modules.m7_dvp.evidence import read_plan, solve_and_record
from modules.m8_cae_prep.ccx_runner import CcxRunResult
from modules.m8_cae_prep.deck_manifest import read_deck_manifest, write_deck_manifest
from modules.m9_results.assess import REPORT_PATH, assess_dat, assess_run
from schemas.versions import M9_CASE_REPORT, VERIFICATION_EVIDENCE, check_schema
from tests.test_m8_preflight import write_preflight_deck

FIXTURE = Path(__file__).resolve().parents[1] / "examples/c5/working-load-synthetic.dat"


class TestM9Assess(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.run = Path(workspace.name)
        generate_dvp_from_spec(out_dir=self.run / "m7_dvp")
        self.plan, _ = read_plan(self.run)
        self.work = next(case for case in self.plan["cae_load_cases"] if case["dvp_id"] == "DVP-04-WORK")
        self.mesh = self.run / "m8_cae"
        self.mesh.mkdir()
        (self.mesh / "mesh_report.json").write_text('{"concept_id":"C5"}', encoding="utf-8")
        write_preflight_deck(self.mesh)

    def case(self, report, dvp_id):
        return next(case for case in report.cases if case.dvp_id == dvp_id)

    def test_synthetic_dat_passes_stress_but_keeps_elastic_residual_unevaluated(self):
        case = assess_dat(FIXTURE, self.work)
        self.assertEqual(case.solver_status, "COMPLETED")
        stress, residual = case.criteria
        self.assertEqual((stress.metric, stress.status), ("max_von_mises_MPa", "PASS"))
        self.assertAlmostEqual(stress.value, 72.67)
        self.assertEqual((residual.metric, residual.status), ("residual_displacement_mm", "NOT_EVALUATED"))
        self.assertEqual(case.acceptance_outcome, "INCOMPLETE")
        self.assertEqual(case.numeric_units["max_von_mises_MPa"], "MPa")

    def test_missing_output_is_never_a_pass(self):
        case = assess_dat(self.run / "absent.dat", self.work)
        self.assertEqual(case.solver_status, "NOT_RUN")
        self.assertEqual(case.acceptance_outcome, "NOT_EVALUATED")
        self.assertTrue(all(item.status == "NOT_EVALUATED" for item in case.criteria))

        report = assess_run(self.run)
        self.assertTrue(all(case.solver_status == "NOT_RUN" for case in report.cases))
        self.assertNotIn("acceptance_pass", report.summary)
        saved = json.loads((self.run / REPORT_PATH).read_text(encoding="utf-8"))
        self.assertEqual(check_schema(saved, M9_CASE_REPORT, allow_legacy=False), "1.0.0")

    def test_completed_output_without_a_value_is_incomplete(self):
        result = CcxRunResult(job_name="C5_PER_WORK", ccx_available=True, completed=True,
                              acceptance_status="EXPLORATORY_ONLY", engineering_validity="EXPLORATORY_UNVALIDATED_MATERIAL",
                              acceptance_results=[{"metric": "max_von_mises_MPa", "value": None, "operator": "<",
                                                   "limit": 355.0, "unit": "MPa", "status": "NOT_AVAILABLE"}])
        with patch("modules.m7_dvp.evidence.run_calculix_deck", return_value=result):
            record = solve_and_record(self.run, "DVP-04-WORK", allow_exploratory=True)
        check_schema(record, VERIFICATION_EVIDENCE, allow_legacy=False)
        case = self.case(assess_run(self.run, write=False), "DVP-04-WORK")
        self.assertEqual((case.solver_status, case.model_currency), ("COMPLETED", "CURRENT"))
        self.assertEqual(case.acceptance_outcome, "INCOMPLETE")
        self.assertEqual(case.engineering_validity, "EXPLORATORY_UNVALIDATED_MATERIAL")

    def test_failure_is_reported_and_a_changed_deck_makes_the_result_stale(self):
        result = CcxRunResult(job_name="C5_PER_WORK", ccx_available=True, completed=True, max_von_mises_MPa=400.0,
                              acceptance_status="EXPLORATORY_ONLY",
                              acceptance_results=[{"metric": "max_von_mises_MPa", "value": 400.0, "operator": "<",
                                                   "limit": 355.0, "unit": "MPa", "status": "FAIL"}])
        with patch("modules.m7_dvp.evidence.run_calculix_deck", return_value=result):
            solve_and_record(self.run, "DVP-04-WORK", allow_exploratory=True)
        self.assertEqual(self.case(assess_run(self.run, write=False), "DVP-04-WORK").acceptance_outcome, "FAIL")
        deck = self.mesh / "C5_PER_WORK.inp"
        deck.write_text(deck.read_text(encoding="utf-8") + "** edited\n", encoding="utf-8")
        case = self.case(assess_run(self.run, write=False), "DVP-04-WORK")
        self.assertEqual((case.model_currency, case.acceptance_outcome), ("STALE_MODEL", "NOT_EVALUATED"))

    def test_blocked_rerun_does_not_erase_a_completed_result(self):
        done = CcxRunResult(job_name="C5_PER_WORK", ccx_available=True, completed=True, acceptance_status="EXPLORATORY_ONLY",
                            acceptance_results=[{"metric": "max_von_mises_MPa", "value": 70.0, "operator": "<",
                                                 "limit": 355.0, "unit": "MPa", "status": "PASS"}])
        with patch("modules.m7_dvp.evidence.run_calculix_deck", return_value=done):
            solve_and_record(self.run, "DVP-04-WORK", allow_exploratory=True)
        with patch("modules.m7_dvp.evidence.run_calculix_deck",
                   return_value=CcxRunResult(job_name="C5_PER_WORK", ccx_available=False, message="No solver")):
            solve_and_record(self.run, "DVP-04-WORK", allow_exploratory=True)
        case = self.case(assess_run(self.run, write=False), "DVP-04-WORK")
        self.assertEqual(case.solver_status, "COMPLETED")
        self.assertEqual(case.numeric_results["max_von_mises_MPa"], 70.0)

    def test_screening_cases_are_flagged(self):
        report = assess_run(self.run, write=False)
        self.assertTrue(self.case(report, "DVP-06-MODAL").screening_only)
        self.assertEqual(self.case(report, "DVP-05-LC4").acceptance_outcome, "NOT_CONFIGURED")
        self.assertFalse(self.case(report, "DVP-04-WORK").screening_only)

    def test_deck_manifest_records_hashes_and_round_trips(self):
        manifest = write_deck_manifest(self.run, "C5", [self.work], {"decks": [{"activity_id": "DVP-04-WORK",
                                                                                  "status": "PASS"}]})
        self.assertEqual([item.file for item in manifest.decks[0].files],
                         ["m8_cae/C5_PER_WORK.inp", "m8_cae/C5_mesh.inp", "m8_cae/C5_sets.inp"])
        self.assertEqual(read_deck_manifest(self.run), manifest)
        self.assertIsNotNone(assess_run(self.run, write=False).deck_manifest_sha256)
