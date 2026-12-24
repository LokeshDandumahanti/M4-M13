"""The second bracket goes through M4 to M8 on its own data. Every value of it is an assumption."""
import json
import math
import re
import tempfile
import unittest
from pathlib import Path

from core.project import load_project
from modules.m4_concepts.templates import generate_concept
from orchestrator import run_m4_to_m8_pipeline

CONCEPT = "E1_plain_L_3p0_ASSUMPTION"


class TestEquipmentBracket(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = load_project("equipment_bracket")
        cls.folder = tempfile.TemporaryDirectory()
        cls.run_dir = Path(cls.folder.name) / "run"
        run_m4_to_m8_pipeline(run_dir=cls.run_dir, project=cls.project)

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def read(self, name):
        return json.loads((self.run_dir / name).read_text(encoding="utf-8"))

    def deck(self, case):
        return (self.run_dir / "m8_cae" / f"{CONCEPT}_{case}.inp").read_text(encoding="utf-8")

    def test_forming_rules_agree_with_the_hand_calculation(self):
        rules = {item["rule"]: item for item in self.read(f"m4_concepts/{CONCEPT}_features.json")["rules"]}
        for name, value, limit in (("hole_to_bend", 27.5, 10.5), ("bolt_edge_distance", 20.0, 10.8),
                                   ("bolt_spacing", 60.0, 21.6), ("bend_radius", 3.0, 3.0), ("flange_flat", 54.0, 12.0)):
            with self.subTest(rule=name):
                self.assertEqual((rules[name]["value_mm"], rules[name]["limit_mm"], rules[name]["status"]),
                                 (value, limit, "PASS"))

    def test_the_sheet_keeps_one_thickness_through_the_bend(self):
        t, r, width = 3.0, 3.0, 100.0
        area = t * (54.0 + 74.0) + math.pi / 4.0 * ((r + t) ** 2 - r ** 2)
        volume = area * width - 2.0 * math.pi * 4.5 ** 2 * t
        mass = self.read("m4_concepts/m4_summary.json")[0]["artifact"]["mass_g"]
        self.assertAlmostEqual(mass, volume * 7850.0e-6, delta=0.02)

    def test_decks_have_two_fixed_clamps_one_loaded_face_and_the_offset_moment(self):
        report = self.read("m8_cae/preflight_report.json")
        self.assertEqual((report["passed"], report["failed"]), (3, 0))
        text = self.deck("SHOCK_Z")
        self.assertEqual(len(re.findall(r"(?m)^\*RIGID BODY", text)), 3)
        for name in ("BOLT_LEFT", "BOLT_RIGHT", "UNIT_FACE"):
            self.assertIn(f"NSET_{name}_COUPLED", text)
        # 584 N down at 20.5 mm outside the face turns the face about Y: (-20.5) * 584 / 1000 = -11.97 N.m
        case = next(item for item in self.read("m7_dvp/dvp_package.json")["cae_load_cases"]
                    if item["load_case_id"] == "SHOCK_Z")
        self.assertEqual(case["force_vector_N"], [0.0, 0.0, -584.0])
        self.assertAlmostEqual(case["moment_vector_Nm"][1], -11.972, places=6)
        self.assertRegex(text, r"-11972\.0")

    def test_nothing_is_rated_approved_or_passed_for_the_engineer(self):
        rows = self.read(f"m6_dfmea/{CONCEPT}_dfmea.json")
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(row["severity"] is None and row["action_priority"] == "PENDING_REVIEW" for row in rows))
        self.assertFalse((self.run_dir / "verification_evidence").exists())

    def test_every_output_carries_the_assumption_label_and_no_seat_wording(self):
        seat_words = re.compile(r"\b(seat|track|riser|SRB-|C5)", re.IGNORECASE)
        files = [path for path in self.run_dir.rglob("*") if path.is_file() and path.suffix in {
            ".json", ".csv", ".sdoc", ".inp", ".py"}]
        self.assertGreater(len(files), 12)
        for path in files:
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertIn("ASSUMPTION", path.name + text)
                text = re.sub(r"\b[0-9a-f]{64}\b", "", text)      # a file hash can start with "c5" by chance
                if path.name == "engineering_basis.json":
                    # The cited studies and recalls are about seats. Everything the pipeline itself says is still checked.
                    self.assertNotIn("SRB-", text)
                    report = json.loads(text)
                    text = json.dumps({**report, "items": [{key: value for key, value in item.items() if key not in ("sources", "says")}
                                                           for item in report["items"]]})
                found = seat_words.search(text)
                self.assertIsNone(found, found and text[max(0, found.start() - 60):found.end() + 60])

    def test_a_changed_dimension_builds(self):
        base = self.project.reference_concept().model_dump()
        with tempfile.TemporaryDirectory() as folder:
            taller, dfm = generate_concept(self.project.concept({**base, "height_mm": 95.0}), Path(folder), project=self.project)
            self.assertEqual(taller.bbox_mm[2], 95.0)
            self.assertTrue(dfm.passed, dfm.violations)
            _, near = generate_concept(self.project.concept({**base, "bolt_from_upright_mm": 15.0}), Path(folder),
                                       project=self.project)
            self.assertTrue(any("Hole-to-bend" in item for item in near.violations))


if __name__ == "__main__":
    unittest.main()
