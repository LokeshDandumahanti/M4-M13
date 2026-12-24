import tempfile
import unittest
import zipfile
from pathlib import Path

from modules.m7_dvp.evidence import evidence_view, read_plan
from scripts.example_runs import EXAMPLES, unpack


class ExampleRunTests(unittest.TestCase):
    def test_solved_examples_open_with_current_results(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("c7b-full", "c7b-thin", "c8-nominal"):
                run = unpack(EXAMPLES / f"{name}.zip", Path(folder))
                records = evidence_view(run, *read_plan(run))["records"]
                records = list(records.values()) if isinstance(records, dict) else records
                self.assertEqual(len(records), 8, name)
                self.assertFalse([item["id"] for item in records if item["stale"]], name)

    def test_an_existing_run_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            kept = Path(folder) / "c7b-full"
            kept.mkdir()
            self.assertIsNone(unpack(EXAMPLES / "c7b-full.zip", Path(folder)))
            self.assertEqual(list(kept.iterdir()), [])

    def test_examples_name_no_personal_folder_and_hold_no_raw_output(self):
        for file in EXAMPLES.glob("*.zip"):
            with zipfile.ZipFile(file) as archive:
                for name in archive.namelist():
                    self.assertFalse(name.endswith((".dat", ".frd")), name)
                    if name.endswith(".json"):
                        self.assertNotIn(b"Users", archive.read(name), f"{file.name}: {name}")


if __name__ == "__main__":
    unittest.main()
