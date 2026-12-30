"""M10 to M13 checks with known answers. No CAD build and no solve."""

import math
import unittest
from types import SimpleNamespace

import numpy as np

from core.features import Feature
from modules.m10_optimisation.study import (_margin, _passes, combine, confirmation_thickness, design_points,
                                           snap_to_gauges)
from modules.m12_dfa.check import mistake_proofing
from modules.m13_tolerancing.stack import _rotate, floor_fastener_fit, hole_position_stack
from scripts.requirement_status import ORDER


def hole(tag, kind, x, y, size, z=1.6):
    return Feature(tag=tag, kind=kind, position_mm=(x, y, z), axis=(0.0, 0.0, 1.0), size_mm=size)


LOCATORS = ["floor_mount_hole", "locating_hole_B", "locating_slot_C"]


class MistakeProofing(unittest.TestCase):
    def test_side_by_side_locators_fit_the_mirror_image(self):
        feats = [hole("floor_mount_hole", "bolt_hole", 21.5, 0, 11), hole("locating_hole_B", "locating_hole", 42, -8.7, 8),
                 hole("locating_slot_C", "slot", 42, 8.7, 8)]
        result = mistake_proofing(feats, LOCATORS)
        self.assertTrue(result["mirror_fits"])
        self.assertFalse(result["turned_fits"])
        self.assertEqual(result["status"], "FAIL")

    def test_offset_slot_stops_the_mirror_image(self):
        feats = [hole("floor_mount_hole", "bolt_hole", 21.5, 0, 11), hole("locating_hole_B", "locating_hole", 42, -8.7, 8),
                 hole("locating_slot_C", "slot", 48, 5.0, 8)]
        self.assertEqual(mistake_proofing(feats, LOCATORS)["status"], "PASS")

    def test_pattern_symmetric_about_the_bolt_fits_turned(self):
        feats = [hole("floor_mount_hole", "bolt_hole", 0, 0, 11), hole("locating_hole_B", "locating_hole", 20, 5, 8),
                 hole("locating_slot_C", "slot", -20, -5, 8)]
        self.assertTrue(mistake_proofing(feats, LOCATORS)["turned_fits"])


class Tolerancing(unittest.TestCase):
    def test_rotation_about_a_line(self):
        moved = _rotate(np.array([[1.0, 0.0, 0.0]]), np.zeros(3), np.array([0.0, 0.0, 1.0]), np.array([math.pi / 2]))
        np.testing.assert_allclose(moved[0], [0.0, 1.0, 0.0], atol=1e-12)

    def test_fixed_fastener_budget(self):
        spec = {"hole_dia_mm": [11.0, 11.27], "bolt_dia_mm": [9.760, 9.972]}
        fit = floor_fastener_fit(spec, {"hole_position_dia_mm": 0.5}, 4.0, 20000, np.random.default_rng(0))
        self.assertAlmostEqual(fit["floor_budget_dia_mm"], 0.528)
        self.assertTrue(fit["worst_case_ok"])

    def test_flat_hole_meets_position_at_the_stated_capability(self):
        feats = [hole("locating_hole_B", "locating_hole", 0, 0, 8), hole("locating_slot_C", "slot", 10, 0, 8),
                 hole("floor_mount_hole", "bolt_hole", 30, 0, 11)]
        frame = {"origin": np.zeros(3) + [0, 0, 1.6], "u": np.array([1.0, 0, 0]), "v": np.array([0, 1.0, 0]),
                 "n": np.array([0, 0, 1.0]), "a_level": 55.0}
        tol = {"hole_position_dia_mm": 0.5, "bend_angle_deg": 1.0}
        row = hole_position_stack(feats, frame, ["floor_mount_hole"], tol, 4.0, 200000, np.random.default_rng(1))[0]
        self.assertEqual(row["bends_between"], [])
        self.assertAlmostEqual(row["share_within_tolerance"], 1 - math.exp(-8), places=3)

    def test_a_bend_between_datum_and_hole_moves_the_hole(self):
        feats = [hole("locating_hole_B", "locating_hole", 40, 0, 8), hole("locating_slot_C", "slot", 50, 0, 8),
                 Feature(tag="bend", kind="bend", position_mm=(0, 0, 1.6), axis=(0, 1, 0), size_mm=3.2),
                 hole("track_mount_hole", "bolt_hole", -20, 0, 10.5, z=53.4)]
        frame = {"origin": np.array([40.0, 0, 1.6]), "u": np.array([1.0, 0, 0]), "v": np.array([0, 1.0, 0]),
                 "n": np.array([0, 0, 1.0]), "a_level": 55.0}
        row = hole_position_stack(feats, frame, ["track_mount_hole"], {"hole_position_dia_mm": 0.5, "bend_angle_deg": 1.0},
                                  4.0, 50000, np.random.default_rng(2))[0]
        self.assertEqual(row["bends_between"], ["bend"])
        self.assertEqual(row["status"], "FAIL")
        self.assertLess(row["bend_tolerance_needed_deg"], 1.0)


class Optimisation(unittest.TestCase):
    def test_design_points_stay_in_the_box(self):
        study = {"seed": 3, "points": 12, "variables": {"thickness_mm": {"low": 2.1, "high": 3.2},
                                                        "bolt_from_web_mm": {"low": 19.5, "high": 24.0}}}
        points = design_points(study)
        self.assertEqual(len(points), 12)
        for p in points:
            self.assertTrue(2.1 <= p["thickness_mm"] <= 3.2 and 19.5 <= p["bolt_from_web_mm"] <= 24.0)

    def test_margin_sign(self):
        self.assertGreater(_margin(8.0, ">=", 5.0), 0)
        self.assertLess(_margin(320.0, "<=", 300.0), 0)
        self.assertTrue(bool(_passes(np.array(299.0), "<=", 300.0)))

    def test_candidates_round_up_to_a_stocked_gauge(self):
        candidates = [{"values": {"thickness_mm": 2.81, "bolt_from_web_mm": 21.0}, "predicted_mass_g": 220.0},
                      {"values": {"thickness_mm": 2.95, "bolt_from_web_mm": 21.0}, "predicted_mass_g": 225.0},
                      {"values": {"thickness_mm": 3.3, "bolt_from_web_mm": 20.0}, "predicted_mass_g": 260.0}]
        snapped = snap_to_gauges(candidates, [2.5, 3.0, 3.2])
        self.assertEqual([c["values"]["thickness_mm"] for c in snapped], [3.0])  # same design twice, one too thick
        self.assertAlmostEqual(snapped[0]["predicted_mass_g"], 220.0 * 3.0 / 2.81)
        self.assertEqual(snapped[0]["snapped_from_mm"], 2.81)
        self.assertIs(snap_to_gauges(candidates, None), candidates)

    def test_confirmation_thickness(self):
        report = {"optimum": {"values": {"thickness_mm": 3.2}}, "robustness": {"thickness_tolerance_mm": 0.35}}
        self.assertEqual(confirmation_thickness(report, "nominal"), ("nominal", 3.2))
        self.assertEqual(confirmation_thickness(report, "thinnest"), ("thinnest", 2.85))
        self.assertEqual(confirmation_thickness(report, 3.0), ("3 mm", 3.0))

    def test_confirmation_needs_the_thinnest_sheet_and_takes_the_worst_status(self):
        nominal = combine({}, "nominal", {"status": "CONFIRMED", "note": "", "run": "a"})
        self.assertEqual(nominal["status"], "INCOMPLETE")
        both = combine(nominal["by_thickness"], "thinnest", {"status": "CONFIRMED", "note": "", "run": "b"})
        self.assertEqual(both["status"], "CONFIRMED")
        failed = combine(both["by_thickness"], "thinnest", {"status": "NOT_CONFIRMED", "note": "", "run": "c"})
        self.assertEqual(failed["status"], "NOT_CONFIRMED")
        self.assertEqual(set(failed["by_thickness"]), {"nominal", "thinnest"})


class WorkbenchJobs(unittest.TestCase):
    def test_unknown_module_is_refused_before_anything_runs(self):
        from pathlib import Path
        from workbench.downstream_view import start
        with self.assertRaises(ValueError):
            start(Path("no-such-run"), "M99", {})


class RequirementStatus(unittest.TestCase):
    def test_fail_outranks_a_pass(self):
        self.assertLess(ORDER.index("FAIL"), ORDER.index("PASS"))
        self.assertLess(ORDER.index("NOT_EVALUATED"), ORDER.index("SCREENED_PASS"))


if __name__ == "__main__":
    unittest.main()
