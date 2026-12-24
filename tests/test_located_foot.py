"""C6 and C7: the gusseted foot with the locating hole and slot that SRB-INT-008 asks for."""

import json
import math
import tempfile
import unittest
from pathlib import Path

from core.project import load_project
from modules.m4_concepts.templates import generate_concept
from modules.m5_screening.screener import screen_concepts
from scripts.run_project import at_thickness


class LocatedFootTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.project = load_project("seat_riser")
        cls.concept = next(item for item in cls.project.concepts() if item.concept_id == "C6_located_L_3p0")

    def build(self, **changes):
        concept = self.project.concept({**self.concept.model_dump(), **changes})
        with tempfile.TemporaryDirectory() as directory:
            artifact, dfm = generate_concept(concept, Path(directory), project=self.project)
            features = json.loads((Path(directory) / f"{concept.concept_id}_features.json").read_text(encoding="utf-8"))
        return artifact, dfm, {item["tag"]: item for item in features["features"]}

    def test_it_has_both_locating_features_and_passes_the_forming_rules(self):
        artifact, dfm, features = self.build()
        # Measured from a corner of the 17 mm nut: 12.0 - 17 / sqrt(3).
        self.assertEqual(dfm.violations, ["SRB-MFG-006: Weld nut corner to edge 2.19 mm < 3.00 mm"])
        self.assertTrue({"locating_hole_B", "locating_slot_C"} <= {item.tag for item in artifact.tagged_regions})
        self.assertFalse(any("no modeled B/C" in item for item in dfm.warnings))
        self.assertTrue(any("mating drawing" in item for item in dfm.warnings))   # positions are a draft
        self.assertEqual(features["locating_hole_B"]["size_mm"], 8.0)

    def test_holes_are_measured_from_the_true_start_of_the_bend(self):
        # Web centre to bend start is t/2 + R = 4.5 mm. The limit is 2.5t + R = 10.5 mm.
        _, _, features = self.build()
        expected = {"floor_mount_hole": 20.5 - 4.5 - 5.5, "track_mount_hole": 20.5 - 4.5 - 5.25,
                    "locating_hole_B": 31.0 - 4.5 - 4.0, "locating_slot_C": 31.0 - 4.5 - 5.0}
        for tag, distance in expected.items():
            self.assertAlmostEqual(features[tag]["measures"]["bend_mm"], distance, msg=tag)
        _, dfm, _ = self.build(bolt_from_web_mm=20.0)
        self.assertTrue(any("Hole-to-bend 10.00 mm" in item for item in dfm.violations), dfm.violations)

    def test_the_floor_clamp_does_not_reach_the_locating_features(self):
        radius = next(item.clamp_radius_mm for item in self.project.spec.interfaces if item.id == "floor")
        for c in self.project.concepts():
            if c.template_name in ("gusseted_L_located", "gusseted_L_sloped"):
                nearest_slot_end = c.locator_from_web_mm - 1.0 - c.bolt_from_web_mm   # 10 mm slot: end arcs centred 1 mm in
                self.assertGreater(math.hypot(nearest_slot_end, c.locator_offset_mm) - 4.0, radius, c.concept_id)

    def test_the_proposed_concept_clears_what_c6_misses(self):
        # C6 falls below 20 Hz with a clamp the size of a washer, and its weld nut is too near the edge.
        c7 = next(item for item in self.project.concepts() if item.concept_id == "C7_located_L_3p2")
        with tempfile.TemporaryDirectory() as directory:
            built = generate_concept(c7, Path(directory), project=self.project)
            score = screen_concepts([built], Path(directory) / "m5", project=self.project).scores[0]
        self.assertEqual((built[1].violations, score.gate_status), ([], "ELIGIBLE"))
        self.assertGreater(score.coarse_first_mode_Hz, 22.0)
        self.assertLess(built[0].mass_g, 300.0)

    def test_a_concept_without_locating_features_fails_m4_and_is_not_screened(self):
        # Decided by upstream on 22 December 2026. The rebuild of the saved C5 results still reports a warning.
        concept = self.project.with_saved_inputs().reference_concept()
        with tempfile.TemporaryDirectory() as directory:
            built = generate_concept(concept, Path(directory), project=self.project)
            score = screen_concepts([built], Path(directory) / "m5", project=self.project).scores[0]
            _, saved = generate_concept(concept, Path(directory), project=self.project.without_locator_gate())
        missing = self.project.spec.cad_review.missing_locators
        self.assertFalse(built[1].passed)
        self.assertEqual(built[1].violations, [missing])
        self.assertEqual((score.gate_status, score.coarse_first_mode_Hz), ("FLAGGED", None))
        self.assertTrue(saved.passed)
        self.assertIn(missing, saved.warnings)
        self.assertTrue(self.project.spec.cad_review.locators_required)

    def test_another_thickness_changes_only_the_thickness_and_the_name(self):
        thin = at_thickness(self.project, self.concept, 2.72)
        self.assertEqual(thin.concept_id, "C6_located_L_3p0_at_2p72")
        self.assertEqual(thin.model_dump(exclude={"concept_id"}),
                         self.concept.model_dump(exclude={"concept_id"}) | {"thickness_mm": 2.72})
        with self.assertRaises(ValueError):
            at_thickness(self.project, self.concept, 30.0)

    def test_c7b_holds_its_limits_across_the_sheet_tolerance(self):
        # IS 1852 allows 0.35 mm either way on 3.2 mm sheet from the widest coils.
        c7b = self.project.reference_concept()
        with tempfile.TemporaryDirectory() as directory:
            thin = generate_concept(at_thickness(self.project, c7b, 2.85), Path(directory), project=self.project)
            nominal, _ = generate_concept(c7b, Path(directory), project=self.project)
            score = screen_concepts([thin], Path(directory) / "m5", project=self.project).scores[0]
        self.assertEqual((thin[1].violations, score.gate_status), ([], "ELIGIBLE"))
        self.assertGreater(score.coarse_first_mode_Hz, 20.0)
        # 3.55 mm is above the allowed nominal range, so its mass is the same step up from nominal.
        self.assertLess(2 * nominal.mass_g - thin[0].mass_g, 300.0)

    def test_c7b_is_the_main_concept_and_the_saved_checks_keep_c5(self):
        self.assertEqual(self.project.reference_concept().concept_id, "C7b_sloped_L_3p2")
        self.assertEqual(self.project.with_saved_inputs().reference_concept().concept_id, "C5_gusseted_L_2p8")

    def test_the_welded_plate_foot_is_three_pieces_inside_the_limits(self):
        foot = next(item for item in self.project.concepts() if item.concept_id == "C8_side_plates_3p2")
        with tempfile.TemporaryDirectory() as directory:
            nominal, dfm = generate_concept(foot, Path(directory), project=self.project)
            thin = generate_concept(at_thickness(self.project, foot, 2.85), Path(directory), project=self.project)
            score = screen_concepts([thin], Path(directory) / "m5", project=self.project).scores[0]
            flat = json.loads((Path(directory) / "C8_side_plates_3p2_flat.json").read_text(encoding="utf-8"))
            features = {row["tag"]: row for row in json.loads(
                (Path(directory) / "C8_side_plates_3p2_features.json").read_text(encoding="utf-8"))["features"]}
        self.assertEqual((dfm.violations, thin[1].violations, score.gate_status), ([], [], "ELIGIBLE"))
        self.assertGreater(score.coarse_first_mode_Hz, 20.0)
        self.assertLess(2 * nominal.mass_g - thin[0].mass_g, 300.0)
        self.assertEqual((sorted(flat["plates"]), len(flat["welds"])), (["plate_left", "plate_right"], 6))
        self.assertTrue(all(row["length_mm"] >= 30.0 for row in flat["welds"]))
        # The 32 mm bolt tool has to fit between the plates, 32.2 mm apart, not only clear the web.
        for tag in ("floor_mount_hole", "track_mount_hole"):
            self.assertAlmostEqual(features[tag]["measures"]["tool_mm"], 16.1)


if __name__ == "__main__":
    unittest.main()
