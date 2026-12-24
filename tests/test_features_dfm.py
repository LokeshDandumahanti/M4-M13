import json
import tempfile
import unittest
from pathlib import Path

from core.features import Feature, RuleUse, formula, run_rule
from core.project import load_project
from modules.m4_concepts.dfm_check import check_concept_dfm, run_rules
from modules.m4_concepts.templates import generate_concept

RULES = load_project().family.rules


def hole(tag, **measures):
    return Feature(tag=tag, kind="bolt_hole", position_mm=(0, 0, 0), axis=(0, 0, 1), size_mm=9.0, measures=measures)


class TestFormingRules(unittest.TestCase):
    def test_only_the_fourth_hole_is_too_near_the_edge_and_is_named(self):
        holes = [hole(f"hole_{n}", edge_mm=12.0) for n in (1, 2, 3)]
        rule, use = RULES["hole_to_edge"], RuleUse(requirement="T-1")
        good = run_rule("hole_to_edge", rule, use, None, [*holes, hole("hole_4", edge_mm=12.0)], 3.0, 3.0)
        self.assertEqual((good.status, good.message), ("PASS", None))
        bad = run_rule("hole_to_edge", rule, use, None, [*holes, hole("hole_4", edge_mm=5.5)], 3.0, 3.0)
        self.assertEqual((bad.status, bad.feature, bad.value_mm, bad.limit_mm), ("FAIL", "hole_4", 5.5, 6.0))
        self.assertEqual(bad.message, "T-1: Hole-to-edge 5.50 mm at hole_4 < 6.00 mm")

    def test_no_matching_feature_is_not_applicable_and_no_measurement_is_not_a_pass(self):
        rule, use = RULES["hole_to_bend"], RuleUse(requirement="T-1")
        self.assertEqual(run_rule("r", rule, use, None, [], 3.0, 3.0).status, "NOT_APPLICABLE")
        open_ = run_rule("r", rule, use, None, [hole("a", bend_mm=40.0), hole("b")], 3.0, 3.0)
        self.assertEqual((open_.status, list(open_.not_checked)), ("NOT_EVALUATED", ["b"]))

    def test_a_hole_that_no_rule_covers_keeps_the_concept_open(self):
        project = load_project()
        with tempfile.TemporaryDirectory() as folder:
            artifact, result = generate_concept(project.concepts()[6], Path(folder))   # C7
            saved = json.loads((Path(folder) / f"{result.concept_id}_features.json").read_text(encoding="utf-8"))
        self.assertTrue(result.passed)
        features = [Feature.model_validate(item) for item in saved["features"]]
        # A slot with no measurements at all, and rules that skip slots.
        slot = Feature(tag="new_slot", kind="slot", position_mm=(0, 0, 0), axis=(0, 0, 1), size_mm=8.0)
        checked = check_concept_dfm(artifact.parameters, artifact.mass_g, artifact.bbox_mm, [*features, slot])
        self.assertFalse(checked.passed)
        self.assertIn("Hole-to-edge distance", checked.unevaluated_checks)

    def test_c2_still_fails_hole_to_bend_and_every_hole_is_listed(self):
        project = load_project()
        with tempfile.TemporaryDirectory() as folder:
            _, result = generate_concept(project.concepts()[1], Path(folder))
            saved = json.loads((Path(folder) / f"{result.concept_id}_features.json").read_text(encoding="utf-8"))
        self.assertEqual(result.violations, ["SRB-MFG-003: Hole-to-bend 9.75 mm < 2.5*t+R (11.00 mm)"])
        rule = next(item for item in saved["rules"] if item["rule"] == "hole_to_bend")
        self.assertEqual((rule["feature"], rule["not_checked"], len(rule["checked"])), ("locating_slot_C", {}, 4))
        self.assertEqual([item["tag"] for item in saved["features"] if item["kind"] in ("bolt_hole", "locating_hole", "slot")],
                         ["floor_mount_hole", "track_mount_hole", "locating_hole_B", "locating_slot_C"])

    def test_a_hole_left_out_of_a_rule_is_named_with_its_reason(self):
        project = load_project()
        hole = Feature(tag="pin", kind="locating_hole", position_mm=(0, 0, 0), axis=(0, 0, 1), size_mm=8.0,
                       measures={"bend_mm": 1.0})
        use = RuleUse(requirement="SRB-MFG-003", not_checked={"pin": "Drilled after bending."})
        result = run_rule("hole_to_bend", project.family.rules["hole_to_bend"], use, None, [hole], 3.0, 3.0)
        self.assertEqual((result.status, result.not_checked), ("NOT_APPLICABLE", {"pin": "Drilled after bending."}))

    def test_the_weld_nut_is_measured_from_its_corner_and_only_where_the_project_gives_one(self):
        project = load_project()
        track = Feature(tag="track_mount_hole", kind="bolt_hole", position_mm=(0, 0, 0), axis=(0, 0, 1), size_mm=10.5,
                        measures={"edge_mm": 7.55})   # 12.8 mm from hole centre to edge
        found = lambda *holes: next(item for item in run_rules(project.concepts()[4], list(holes), project) if item.rule == "weld_nut_to_edge")
        near = found(track)
        self.assertEqual((near.status, near.limit_mm), ("FAIL", 3.0))
        self.assertAlmostEqual(near.value_mm, 12.8 - 17.0 / 3 ** 0.5, places=3)
        self.assertEqual(found(track.model_copy(update={"measures": {"edge_mm": 7.60}})).status, "PASS")
        self.assertEqual(found(track.model_copy(update={"tag": "other"})).status, "NOT_APPLICABLE")
        self.assertEqual(track.measures, {"edge_mm": 7.55})   # the feature itself is not changed

    def test_a_limit_formula_is_read_and_never_run(self):
        self.assertEqual(formula("2.5*t + R"), {"t": 2.5, "R": 1.0})
        self.assertEqual(formula("1.2*d"), {"d": 1.2})
        for text in ("__import__('os')", "t**2", "2*t - R", "t + t", "", "3"):
            with self.assertRaises(ValueError):
                formula(text)

    def test_envelope_follows_the_foot_position(self):
        project = load_project()
        values = project.concepts()[4].model_dump()
        rear = project.concept(values)
        front = project.concept({**values, "foot_position": "front_inboard"})
        spec = project.requirements["assumptions"]["A17"]
        self.assertEqual(project.envelope(rear), ("rear_inboard", spec["rear_xyz_mm"]))
        self.assertEqual(project.envelope(front), ("front_inboard", spec["front_xyz_mm"]))


if __name__ == "__main__":
    unittest.main()
