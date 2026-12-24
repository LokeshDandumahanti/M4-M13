"""Offline provenance, compatibility and numerical verification safeguards."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from workbench import solver_exchange as exchange


class SolverExchangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.run = Path(self.temp.name) / "synthetic-verification"
        (self.run / "m8_cae").mkdir(parents=True)
        self.deck = self.run / "m8_cae/tiny.inp"
        self.deck.write_text(exchange.BENCHMARK_DECK)
        (self.run / "m8_cae/deck_manifest.json").write_text(json.dumps({"decks": [
            {"load_case_id": "tiny", "deck": "m8_cae/tiny.inp", "analysis_type": "linear_static"}]}))
        self.payload = exchange.status(self.run, "tiny")["import_template"]
        self.payload.update(solver="Independent solver", solver_version="1.2", run_reference="Run 2026-001")
        self.payload["setup"]["reference"] = "Setup audit 001"
        self.payload["result_artifact"]["sha256"] = "a" * 64
        for item in self.payload["metrics"]:
            item["value"] = 10.0
        self.reference = {"status": "FIELDS_AVAILABLE", "metrics": {"displacement_magnitude": 10.0, "von_mises": 10.0},
            "frame_index": 0, "frame": {"step": 1, "value": 1.0}, "fingerprint": "local-reference-a",
            "exact_exported_deck_execution": True}

    def tearDown(self):
        self.temp.cleanup()

    def imported(self, payload=None):
        with patch.object(exchange, "_local_reference", return_value=copy.deepcopy(self.reference)):
            return exchange.import_result(self.run, "tiny", payload or self.payload)

    def test_export_carries_exact_source_bytes_and_hashes(self):
        result = exchange.export_case(self.run, "tiny")
        with zipfile.ZipFile(self.run / result["file"]) as archive:
            brief = json.loads(archive.read("case-brief.json"))
            self.assertEqual(archive.read("m8_cae/tiny.inp"), self.deck.read_bytes())
            for item in brief["files"]:
                self.assertEqual(hashlib.sha256(archive.read(item["path"])).hexdigest(), item["sha256"])
        self.assertFalse(result["engineering_approval"])
        self.assertTrue(result["local_only"])

    def test_like_for_like_agreement_never_records_approval(self):
        result = self.imported()
        self.assertEqual(result["comparison_status"], "COMPARABLE")
        self.assertTrue(all(item["status"] == "WITHIN_TOLERANCE" for item in result["metrics"]))
        self.assertFalse(result["engineering_approval"])
        self.assertTrue(any("not been independently authenticated" in item for item in result["open_checks"]))

    def test_numerical_disagreement_is_preserved(self):
        self.payload["metrics"][0]["value"] = 12.0
        self.assertEqual(self.imported()["metrics"][0]["status"], "DIFFERS")

    def test_different_stress_basis_or_region_is_not_comparable(self):
        self.payload["metrics"][1]["basis"] = "integration_point_maximum"
        self.assertEqual(self.imported()["metrics"][1]["status"], "NOT_COMPARABLE")

    def test_noncanonical_units_and_unknown_metrics_are_not_comparable(self):
        self.payload["metrics"][0]["unit"] = "m"
        self.payload["metrics"][1]["name"] = "unconfigured_peak"
        self.assertTrue(all(item["status"] == "NOT_COMPARABLE" for item in self.imported()["metrics"]))

    def test_different_frame_or_modified_execution_is_not_comparable(self):
        self.payload["metrics"][0]["frame_value"] = .5
        self.reference["exact_exported_deck_execution"] = False
        self.assertTrue(all(item["status"] == "NOT_COMPARABLE" for item in self.imported()["metrics"]))

    def test_missing_local_fields_remain_unevaluated(self):
        self.reference["metrics"] = {}
        self.assertEqual(self.imported()["comparison_status"], "NOT_COMPARABLE")

    def test_source_hashes_load_case_and_fingerprint_must_match(self):
        for key, value in [("source_case_fingerprint", "b" * 64), ("load_case_id", "other")]:
            payload = copy.deepcopy(self.payload); payload[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): self.imported(payload)
        self.payload["source_files"][0]["sha256"] = "b" * 64
        with self.assertRaises(ValueError): self.imported()

    def test_self_claimed_pass_and_nonfinite_boolean_numeric_values_rejected(self):
        for value in [float("nan"), float("inf"), True, -1.0]:
            payload = copy.deepcopy(self.payload); payload["metrics"][0]["value"] = value
            with self.subTest(value=value), self.assertRaises(ValueError): self.imported(payload)
        self.payload["status"] = "PASS"
        with self.assertRaises(ValueError): self.imported()

    def test_template_placeholders_and_paths_rejected(self):
        for path in ["../outside.inp", "C:/outside.inp", "m8_cae\\tiny.inp"]:
            payload = copy.deepcopy(self.payload); payload["source_files"][0]["path"] = path
            with self.subTest(path=path), self.assertRaises(ValueError): self.imported(payload)
        self.payload["solver_version"] = "Enter version"
        with self.assertRaises(ValueError): self.imported()

    def test_duplicate_metrics_and_oversized_payload_rejected(self):
        self.payload["metrics"].append(copy.deepcopy(self.payload["metrics"][0]))
        with self.assertRaises(ValueError): self.imported()
        with self.assertRaises(ValueError): exchange.import_result(self.run, "tiny", {"junk": "x" * exchange.MAX_IMPORT_BYTES})

    def test_changed_source_and_local_fields_invalidate_old_comparisons(self):
        self.imported()
        with patch.object(exchange, "_local_reference", return_value=self.reference):
            self.assertEqual(exchange.status(self.run, "tiny")["comparisons"][0]["currency"], "CURRENT")
        changed = {**self.reference, "fingerprint": "local-reference-b"}
        with patch.object(exchange, "_local_reference", return_value=changed):
            self.assertEqual(exchange.status(self.run, "tiny")["comparisons"][0]["currency"], "STALE")
        self.deck.write_text(exchange.BENCHMARK_DECK + "\n** changed source\n")
        self.assertEqual(exchange.status(self.run, "tiny")["comparisons"][0]["currency"], "STALE")

    def test_independent_tetrahedron_matches_closed_form(self):
        result = exchange._scipy_tetrahedron()
        self.assertAlmostEqual(result["displacement_vectors"][3][2], .002122448979591837)
        self.assertAlmostEqual(result["von_mises_MPa"], 342.8571428571429)
        self.assertEqual(result["displacement_vectors"][:3], [[0., 0., 0.]] * 3)

    def test_status_is_offline_and_has_no_connector_claim(self):
        result = exchange.status(self.run, "tiny")
        self.assertTrue(result["capabilities"]["local_only"])
        self.assertFalse(result["capabilities"]["network_access"])
        self.assertNotIn("connector", result)


if __name__ == "__main__":
    unittest.main()
