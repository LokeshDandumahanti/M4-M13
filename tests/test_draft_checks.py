"""Every invented quote, number, standard, feature, link or rating in a drafted line must be caught and named."""

from __future__ import annotations

import unittest

from pydantic import ValidationError

from core.features import Feature
from core.project import load_project
from modules.agents.checks import check_coverage, check_duplicates, check_line, label, quote_is_exact
from modules.agents.draft import Claim, DfmeaLine, NoFailureMode, TestLine
from modules.agents.sources import NoWording, SourceBook
from modules.agents.text_facts import codes, quantities, standards

FEATURES = [Feature(tag=tag, kind=kind, position_mm=(0, 0, 0), axis=(0, 0, 1), size_mm=size) for tag, kind, size in (
    ("floor_mount_hole", "bolt_hole", 11.0), ("floor_bend", "bend", 3.0), ("locating_slot_C", "slot", 8.0))]
FIT = "LH/RH and front/rear feet shall not fit in a wrong position"
HEIGHT = "foot height and face angle alone set the seat position"
BEND = "The grade shall bend to an inside radius of 1 t without cracking"


def claim(text, kind="none", source="", quote=""):
    return Claim(text=text, source_kind=kind, source_id=source, quote=quote)


def fit_line(**changes) -> DfmeaLine:
    return DfmeaLine.model_validate({
        "line_id": "AI-DFMEA-01", "requirement_ids": ["SRB-ASM-002"],
        "function": claim("Feet cannot be fitted in the wrong place", "requirement", "SRB-ASM-002", FIT),
        "failure_mode": claim("A foot can be bolted on in the wrong position", "requirement", "SRB-ASM-002", FIT),
        "failure_effect": claim("The seat sits at the wrong height or angle", "requirement", "SRB-PKG-002", HEIGHT),
        "failure_cause": claim("The locating hole and slot also accept the wrong foot"),
        "cause_kind": "design",
        "prevention": claim("Asymmetric locating features", "requirement", "SRB-ASM-002", "through asymmetric locating features"),
        "detection": claim("Trial fit of all feet", "test", "DVP-18-FITUP", "Verify correct orientation only"),
        "test_id": "DVP-18-FITUP", **changes})


def new_test(**changes) -> TestLine:
    return TestLine.model_validate({
        "line_id": "AI-DVP-01", "failure_line_id": "AI-DFMEA-01", "requirement_ids": ["SRB-MAT-004"],
        "purpose": claim("Show that the bend does not crack", "requirement", "SRB-MAT-004", BEND),
        "name": "Bend coupon check", "method": "physical_test",
        "setup": claim("Coupons cut along and across the rolling direction", "requirement", "SRB-MAT-004",
                       "coupons cut along and across the rolling direction"),
        "measurement": claim("Look for cracks at the bend"),
        "limit": claim("No crack at an inside radius of 1 t", "requirement", "SRB-MAT-004", BEND), **changes})


class SourceBookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = SourceBook.from_project(load_project(), FEATURES)

    def errors(self, line, **options):
        return {(item.check, item.where) for item in check_line(line, self.book, **options) if item.level == "error"}


class CorrectLineTests(SourceBookTests):
    def test_a_correct_line_passes_and_shows_its_assumptions(self):
        found = check_line(fit_line(), self.book)
        self.assertEqual([item for item in found if item.level == "error"], [])
        self.assertEqual(label(found), "Assumption")
        self.assertIn("failure_cause", {item.where for item in found if item.level == "assumption"})

    def test_a_fully_sourced_line_is_labelled_sourced(self):
        cause = claim("Handedness is not visibly marked", "requirement", "SRB-ASM-002", "handedness shall be visibly marked")
        effect = claim("A foot does not fit", "requirement", "SRB-ASM-002", FIT)
        self.assertEqual(label(check_line(fit_line(failure_cause=cause, failure_effect=effect), self.book)), "Sourced")

    def test_a_claim_on_an_assumed_value_is_an_assumption(self):
        effect = claim("The residual set is above 0.1 mm", "requirement", "SRB-PER-001", "residual deformation ≤ 0.1 mm")
        found = check_line(fit_line(failure_effect=effect), self.book)
        self.assertIn(("failure_effect", "assumption"), {(item.where, item.level) for item in found})

    def test_correct_new_test_passes(self):
        self.assertEqual(self.errors(new_test()), set())

    def test_every_source_can_be_quoted(self):
        for source in self.book.sources.values():
            self.assertTrue(quote_is_exact(source.text, source.text), source.id)
            quoted = quantities(source.text)
            self.assertEqual(quoted, quantities(source.text))

    def test_number_forms_match_their_source(self):
        for text, quote, source in (
            ("Cracks before 100000 cycles", "Each foot shall survive 100,000 cycles", "SRB-PER-002"),
            ("Cracks before one hundred thousand cycles", "Each foot shall survive 100,000 cycles", "SRB-PER-002"),
            ("Cracks within 100k cycles", "Each foot shall survive 100,000 cycles", "SRB-PER-002"),
            ("Strength drops at -30 °C", "No loss of strength or coating adhesion over −30 °C to +85 °C", "SRB-ENV-006"),
            ("The bolt does not enter an 11 mm hole", "Floor-bolt clearance holes Ø11 mm", "SRB-INT-007"),
            ("Angle off by more than 0.5°", "cushion pitch to the package angle ±0.5°", "SRB-PKG-003"),
            ("Torque outside 50 ± 5 Nm", "Tightening torque 50 ± 5 N·m", "SRB-INT-006"),
            ("Sheet thinner than 2.0 mm", "set by analysis within 2.0–3.2 mm", "SRB-MAT-008"),
        ):
            with self.subTest(text):
                line = fit_line(failure_effect=claim(text, "requirement", source, quote))
                self.assertEqual(self.errors(line), set())


class PlantedErrorTests(SourceBookTests):
    """One false statement in an otherwise correct line. The check and the field must both be right."""

    def test_each_planted_error_is_caught(self):
        def effect(text, quote=HEIGHT, source="SRB-PKG-002", kind="requirement"):
            return {"failure_effect": claim(text, kind, source, quote)}
        plain = "The seat sits at the wrong height"
        for name, changes, expected in (
            ("invented quote", effect(plain, "foot height shall be checked daily"), ("quote", "failure_effect")),
            ("changed word in a quote", effect(plain, "foot height and face angle together set the seat position"), ("quote", "failure_effect")),
            ("quote from another source", effect(plain, FIT), ("quote", "failure_effect")),
            ("quote that cuts a number", effect(plain, "0 N with residual deformation", "SRB-PER-001"), ("quote", "failure_effect")),
            ("quote too short", effect(plain, "foot height"), ("quote", "failure_effect")),
            ("no quote", effect(plain, ""), ("quote", "failure_effect")),
            ("invented requirement as source", effect(plain, HEIGHT, "SRB-PKG-099"), ("source", "failure_effect")),
            ("invented recall", effect(plain, HEIGHT, "24V-123", "public_record"), ("source", "failure_effect")),
            ("invented number", effect("The seat sits 7 mm too high"), ("number", "failure_effect")),
            ("number in words", effect("The seat sits seven millimetres too high"), ("number", "failure_effect")),
            ("right number, wrong unit", effect("Off by 2 cm", "within ±2 mm in x and z"), ("number", "failure_effect")),
            ("lost minus sign", effect("Brittle at 30 °C", "adhesion over −30 °C to +85 °C", "SRB-ENV-006"), ("number", "failure_effect")),
            ("added plus-minus", effect("Off by ±250 N", "static vertical working load ≥ 250 N", "SRB-PER-001"), ("number", "failure_effect")),
            ("number without a source", {"failure_cause": claim("The slot is 2 mm too wide")}, ("number", "failure_cause")),
            ("invented standard", effect("The seat fails IS 13750"), ("standard", "failure_effect")),
            ("standard without a number", effect("The seat does not follow ISO rules"), ("standard", "failure_effect")),
            ("standard with a wrong number", effect("Fails UN R14"), ("standard", "failure_effect")),
            ("invented thread", effect("An M12 bolt does not fit"), ("code", "failure_effect")),
            ("feature the part lacks", effect("A crack starts at the weld toe"), ("feature", "failure_effect")),
            ("feature named in the quote only", effect("The weld seam breaks", "no fracture of the bracket, its welds", "SRB-SAF-002"), ("feature", "failure_effect")),
            ("feature field the part lacks", {"feature": "pressed"}, ("feature", "feature")),
            ("material from elsewhere", effect("The rubber mount tears"), ("feature", "failure_effect")),
            ("invented requirement", {"requirement_ids": ["SRB-ASM-002", "SRB-ASM-077"]}, ("link", "requirement_ids")),
            ("repeated requirement", {"requirement_ids": ["SRB-ASM-002", "SRB-ASM-002"]}, ("link", "requirement_ids")),
            ("invented test", {"test_id": "DVP-99"}, ("link", "test_id")),
            ("test for something else", {"test_id": "DVP-16-CORROSION"}, ("link", "test_id")),
            ("library entry for welds", {"library_id": "weld_crack"}, ("link", "library_id")),
            ("function from another requirement", {"requirement_ids": ["SRB-ASM-001"], "test_id": None}, ("link", "function")),
            ("rating", effect("Severity 9 for the occupant"), ("judgement", "failure_effect")),
            ("ranked risk", effect("High risk of a wrong seat position"), ("judgement", "failure_effect")),
            ("priority", effect("Action Priority H"), ("judgement", "failure_effect")),
            ("result", {"detection": claim("Fit-up has been verified", "test", "DVP-18-FITUP", "Verify correct orientation only")}, ("judgement", "detection")),
            ("pass", {"detection": claim("The foot passes the trial fit", "test", "DVP-18-FITUP", "Verify correct orientation only")}, ("judgement", "detection")),
            ("claimed analysis", effect("Analysis shows the seat is low"), ("judgement", "failure_effect")),
            ("AI posing as an engineer", effect(plain, "", "upstream", "engineer"), ("source", "failure_effect")),
            ("source and no source", {"failure_cause": claim("The slot is too wide", "none", "SRB-ASM-002")}, ("source", "failure_cause")),
        ):
            with self.subTest(name):
                line = fit_line(**changes)
                self.assertIn(expected, self.errors(line))
                self.assertEqual({where for _, where in self.errors(line)}, {expected[1]}, "another field was blamed")
                self.assertEqual(label(check_line(line, self.book)), "Needs fixing")

    def test_each_planted_error_in_a_test_is_caught(self):
        sourced = ("requirement", "SRB-MAT-004", BEND)
        for name, changes, expected in (
            ("invented limit", {"limit": claim("Crack shorter than 0.2 mm", *sourced)}, ("number", "limit")),
            ("limit without a source", {"limit": claim("No visible crack")}, ("test", "limit")),
            ("limit from the library", {"limit": claim("No crack", "library", "bend_crack", "Bend cracks during forming")}, ("test", "limit")),
            ("invented sample count", {"samples": claim("Five coupons", *sourced)}, ("number", "samples")),
            ("sample count without a source", {"samples": claim("Several coupons")}, ("test", "samples")),
            ("invented load", {"setup": claim("Press with 40 kN", *sourced)}, ("number", "setup")),
            ("figure in the name", {"name": "Bend check at 90°"}, ("number", "name")),
            ("no measurement", {"measurement": None}, ("test", "measurement")),
            ("planned test with its own limit", {"existing_test_id": "DVP-08-COUPONS", "name": "", "method": None,
                                                 "setup": None, "measurement": None}, ("test", "limit")),
        ):
            with self.subTest(name):
                self.assertIn(expected, self.errors(new_test(**changes)))

    def test_a_missing_limit_is_shown_as_open(self):
        found = check_line(new_test(limit=None), self.book)
        self.assertIn(("limit", "Limit not agreed.", "note"), {(item.where, item.message, item.level) for item in found})

    def test_only_an_engineers_edit_may_name_an_engineer(self):
        line = fit_line(failure_cause=claim("The slot is 2 mm too wide", "engineer", "upstream"))
        self.assertIn(("source", "failure_cause"), self.errors(line))
        self.assertEqual(self.errors(line, by_engineer=True), set())
        self.assertIn(("source", "failure_cause"), self.errors(
            fit_line(failure_cause=claim("The slot is too wide", "engineer", " ")), by_engineer=True))
        rated = fit_line(failure_cause=claim("Severity 9", "engineer", "upstream"))
        self.assertIn(("judgement", "failure_cause"), self.errors(rated, by_engineer=True))

    def test_a_line_has_no_field_for_a_rating(self):
        for field in ("severity", "occurrence", "detection_rating", "action_priority", "approved", "result"):
            with self.subTest(field), self.assertRaises(ValidationError):
                fit_line(**{field: 5})


class WholeDraftTests(SourceBookTests):
    def test_every_requirement_needs_a_mode_or_a_reason(self):
        excuse = NoFailureMode(requirement_id="SRB-QUA-002", kind="management", reason="It sets the project's quality process.")
        asked = ["SRB-ASM-002", "SRB-QUA-002", "SRB-MAT-004"]
        found = check_coverage([fit_line()], [excuse], self.book, asked)
        self.assertEqual([(item.check, item.where) for item in found], [("coverage", "SRB-MAT-004")])

    def test_a_reason_is_checked_too(self):
        def found(**changes):
            reason = NoFailureMode.model_validate({"requirement_id": "SRB-QUA-002", "kind": "management",
                                                   "reason": "It sets the project's quality process.", **changes})
            return {item.check for item in check_coverage([fit_line()], [reason], self.book, [])}
        self.assertEqual(found(), set())
        self.assertEqual(found(kind="covered", covered_by="DFMEA-02"), set())
        self.assertEqual(found(kind="covered"), {"link"})
        self.assertEqual(found(kind="covered", covered_by="DFMEA-55"), {"link"})
        self.assertEqual(found(reason="Reviewed at level 5 by the supplier."), {"number"})
        self.assertEqual(found(reason="This is a low risk for the part."), {"judgement"})
        self.assertEqual(found(requirement_id="SRB-ASM-002"), {"coverage"})

    def test_repeated_lines_are_reported(self):
        second = fit_line(line_id="AI-DFMEA-02")
        self.assertEqual([item.where for item in check_duplicates([fit_line(), second])], ["AI-DFMEA-02"])
        other = fit_line(line_id="AI-DFMEA-02", failure_mode=claim("Handedness is not marked"))
        self.assertEqual(check_duplicates([fit_line(), other]), [])
        library = [fit_line(library_id="springback"), other.model_copy(update={"library_id": "springback"})]
        self.assertEqual(len(check_duplicates(library)), 1)


class SourceTests(SourceBookTests):
    def test_the_book_holds_this_part_only(self):
        self.assertEqual(len(self.book.requirement_ids), 96)
        self.assertIsNone(self.book.get("library", "weld_crack"))
        self.assertIsNotNone(self.book.get("library", "weld_nut"))
        self.assertIn("weld_nut", self.book.features)
        self.assertEqual(self.book.absent, ("SRB-CST-002", "SRB-CST-003"))
        self.assertIn("diameter 11 mm", self.book.get("part", "floor_mount_hole").text)
        self.assertIn("5 per part number", self.book.get("test", "DVP-10-DRAWING").text)

    def test_a_project_without_wording_stops(self):
        with self.assertRaisesRegex(NoWording, "no requirement wording"):
            SourceBook.from_project(load_project("equipment_bracket"), FEATURES)

    def test_changed_wording_changes_the_source_hash(self):
        source = self.book.get("requirement", "SRB-ASM-002")
        self.assertNotEqual(source.sha256, type(source)(source.kind, source.id, source.text + ".").sha256)


class TextFactTests(unittest.TestCase):
    def test_numbers_in_one_text(self):
        for text, expected in {
            "E ≈ 2.1 × 10⁵ MPa": ["210000 MPa"], "120 × 80 × 60 mm": ["120 mm", "80 mm", "60 mm"],
            "twenty-two samples": ["22"], "one foot": [], "one sample": ["1"], "minus 5 °C": ["-5 °C"],
            "M10 × 1.25 bolt": ["1.25"], "SRB-ASM-002 under LC4": [], "to ISO 2409, class 0": ["0"], "0.1 t": ["0.1 t"],
        }.items():
            with self.subTest(text):
                self.assertEqual([str(item) for item in quantities(text)], expected)

    def test_standards_and_codes(self):
        self.assertEqual(set(standards("AIS-098, UN R14 and JIS B 1196. It IS new.")), {"AIS098", "UNR14", "JISB1196"})
        self.assertEqual(codes("M10 bolt to ISO 898-1 under LC4 of SRB-SAF-003"), {"M10", "LC4", "SRB-SAF-003"})


if __name__ == "__main__":
    unittest.main()
