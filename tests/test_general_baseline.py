"""The reference comparisons must notice every change that is not approved."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from scripts.compare_c5_baseline import ALLOWED_DIFFERENCES, BASELINE, CONCEPT, AllowedDifference, compare
from scripts.compare_general_baseline import BASELINE as GENERAL
from scripts.compare_general_baseline import (C6_BASELINE, C6_CONCEPT, C6_RUN_FILE, CONCEPTS_FILE, RUN_FILE,
                                              compare_c6, compare_concepts, compare_run, decided_differences, write_c6)

PLAN = "m7_dvp/dvp_package.json"


class C5ComparisonTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.run_dir = Path(directory.name) / "run"
        shutil.copytree(BASELINE, self.run_dir)

    def compare(self, allowed=()):
        return compare(self.run_dir, allowed=allowed)

    def edit(self, name: str, change) -> None:
        path = self.run_dir / name
        document = json.loads(path.read_text(encoding="utf-8"))
        change(document)
        path.write_text(json.dumps(document), encoding="utf-8")

    def test_identical_run_matches(self) -> None:
        self.assertFalse([name for name, found in self.compare().items() if found])

    def test_changed_number_is_named(self) -> None:
        self.edit("m4_concepts/m4_summary.json", lambda d: d[0]["artifact"].update(mass_g=264.0))
        self.assertIn("mass_g", self.compare()["m4_concepts/m4_summary.json"][0])

    def test_changed_deck_line_is_named(self) -> None:
        name = f"m8_cae/{CONCEPT}_LC4.inp"
        path = self.run_dir / name
        path.write_text(path.read_text(encoding="utf-8").replace("9192.39", "9192.40", 1), encoding="utf-8")
        self.assertIn("9192.40", self.compare()[name][0])

    def test_missing_file_is_not_a_match(self) -> None:
        (self.run_dir / PLAN).unlink()
        self.assertEqual(self.compare()[PLAN], ["missing from the new run"])

    def test_new_field_needs_approval_with_its_exact_value(self) -> None:
        self.edit(PLAN, lambda d: d["cae_load_cases"][0].update(extra=[1]))
        self.assertIn("extra: only in the new run", self.compare()[PLAN][0])
        approved = AllowedDifference(PLAN, "/cae_load_cases/0/extra", [1], "test")
        self.assertEqual(self.compare((approved,))[PLAN], [])
        self.assertIn("approved value [2]", self.compare((approved._replace(expected=[2]),))[PLAN][0])

    def test_approved_change_that_is_absent_is_reported(self) -> None:
        approved = AllowedDifference(PLAN, "/extra", 1, "test")
        self.assertIn("missing from the new run", self.compare((approved,))[PLAN][0])

    def test_every_approved_change_has_a_reason_and_is_in_the_plan_file(self) -> None:
        for item in ALLOWED_DIFFERENCES:
            self.assertTrue(item.reason)
            self.assertEqual(item.file, PLAN)


class GeneralComparisonTests(unittest.TestCase):
    def test_reference_covers_five_concepts_and_reports_changes(self) -> None:
        reference = json.loads((GENERAL / CONCEPTS_FILE).read_text(encoding="utf-8"))
        self.assertEqual(len(reference["m4"]), 5)
        self.assertEqual(compare_concepts(reference, allowed=()), [])
        reference["m4"][1]["dfm"]["passed"] = True
        self.assertIn("/m4/C2_hat_heavy_3p0/dfm/passed", compare_concepts(reference, allowed=())[0])

    def test_a_decided_change_must_be_present_and_never_touches_c5(self) -> None:
        decided = decided_differences()
        self.assertTrue(decided)
        self.assertFalse([item.path for item in decided if "C5_" in item.path and "dfmea_method" not in item.path])
        reference = json.loads((GENERAL / CONCEPTS_FILE).read_text(encoding="utf-8"))
        self.assertTrue(any("C4_u_channel_2p6/dfm/passed" in line for line in compare_concepts(reference)))

    def test_changed_or_missing_run_file_is_named(self) -> None:
        reference = self.with_decisions(GENERAL, RUN_FILE)
        self.assertEqual(compare_run(reference), [])
        name = "m7_dvp/rtm_v1.sdoc"
        reference["sha256"][name] = "0" * 64
        self.assertIn(name, compare_run(reference)[0])
        reference["sha256"][name] = None
        self.assertEqual(compare_run(reference), [f"{name}: missing from the new run"])


    @staticmethod
    def with_decisions(baseline: Path, name: str) -> dict:
        """A saved file as a new run should give it: with the engineer's later decisions."""
        saved = json.loads((baseline / name).read_text(encoding="utf-8"))
        for item in decided_differences(baseline):
            if item.file == name:
                saved["sha256"][item.path.split("/")[-1].replace("~1", "/")] = item.expected
        return saved

    def test_a_decided_file_hash_must_be_the_approved_one(self) -> None:
        for baseline, name in ((GENERAL, RUN_FILE), (C6_BASELINE, C6_RUN_FILE)):
            old = json.loads((baseline / name).read_text(encoding="utf-8"))
            self.assertIn("approved value", compare_run(old, baseline, name)[0])


class C6ComparisonTests(unittest.TestCase):
    """The mesh, node sets and tables are kept as hashes, so a copy of the reference reports only those as missing."""

    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.run_dir = Path(directory.name) / "run"
        shutil.copytree(C6_BASELINE, self.run_dir)

    def test_every_saved_file_matches_itself_and_nothing_missing_passes(self) -> None:
        results = compare_c6(self.run_dir)
        hashes = results.pop("file hashes")
        self.assertFalse([name for name, found in results.items() if found])
        self.assertIn(f"m8_cae/{C6_CONCEPT}_mesh.inp: missing from the new run", hashes)

    def test_changed_deck_and_dfmea_are_named(self) -> None:
        deck, table = f"m8_cae/{C6_CONCEPT}_LC4.inp", f"m6_dfmea/{C6_CONCEPT}_dfmea.json"
        path = self.run_dir / deck
        path.write_text(path.read_text(encoding="utf-8") + "*STEP\n", encoding="utf-8")
        rows = json.loads((self.run_dir / table).read_text(encoding="utf-8"))
        (self.run_dir / table).write_text(json.dumps(rows[:-1]), encoding="utf-8")
        results = compare_c6(self.run_dir)
        self.assertTrue(results[deck])
        self.assertTrue(results[table])

    def test_changed_mesh_hash_is_named(self) -> None:
        saved = GeneralComparisonTests.with_decisions(C6_BASELINE, C6_RUN_FILE)
        self.assertEqual(compare_run(saved, C6_BASELINE, C6_RUN_FILE), [])
        name = f"m8_cae/{C6_CONCEPT}_mesh.inp"
        saved["sha256"][name] = "0" * 64
        self.assertIn(name, compare_run(saved, C6_BASELINE, C6_RUN_FILE)[0])

    def test_an_unsolved_run_is_not_reported_as_matching_the_results(self) -> None:
        shutil.rmtree(self.run_dir / "m9_results")
        self.assertIsNone(compare_c6(self.run_dir)["m9_results/m9_report.json"])

    def test_an_incomplete_run_is_not_saved_as_the_reference(self) -> None:
        with self.assertRaisesRegex(ValueError, "incomplete"):
            write_c6(self.run_dir, self.run_dir.parent / "new")
        self.assertFalse((self.run_dir.parent / "new").exists())


if __name__ == "__main__":
    unittest.main()
