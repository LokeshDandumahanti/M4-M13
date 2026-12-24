"""The test-plan agent links or drafts tests. It may not invent a limit, a load or a sample count."""

from __future__ import annotations

import json
import unittest

from modules.agents.runner import DraftFile, load_role
from modules.agents.test_plan import draft_tests
from tests.test_agent_runner import DraftingCase, Script, good_line, statement
from tests.test_draft_checks import BEND

COUPONS = "check 1t bendability in both rolling directions"


def crack_line() -> dict:
    return good_line("SRB-MAT-004", function=statement("Bend without cracks", "SRB-MAT-004", BEND),
                     failure_mode=statement("The sheet cracks at the bend"), prevention=statement("A larger bend radius"),
                     detection=statement("Bend coupons"), test_id="DVP-08-COUPONS")


def linked(line_id="AI-DFMEA-01", test_id="DVP-08-COUPONS", **changes) -> dict:
    return {"failure_line_id": line_id, "existing_test_id": test_id, "new_test": None,
            "purpose": statement("The coupons show a crack", "DVP-08-COUPONS", COUPONS), **changes}


def drafted(**changes) -> dict:
    new = {"name": "Bend coupon check", "method": "physical_test", "setup": statement("Bend coupons in both directions"),
           "measurement": statement("Look for cracks"), "limit": None, "samples": None, **changes}
    return linked(test_id=None, new_test=new, purpose=statement("It shows a crack"))


class PlanAgentTests(DraftingCase):
    def dfmea(self, *lines) -> None:
        asked = [line["requirement_ids"][0] for line in lines]
        self.run_with(*({"lines": [line], "no_failure_mode": []} for line in lines), asked=asked)

    def plan(self, *replies) -> tuple[DraftFile, Script]:
        script = Script(*replies)
        draft = draft_tests(load_role("test_plan"), self.book, self.out.with_name("plan"), self.project,
                            self.out / "dfmea_draft.json", ask=script)
        self.assertEqual(script.replies, [])
        return draft, script

    def test_a_planned_test_is_linked(self):
        self.dfmea(crack_line())
        draft, script = self.plan({"lines": [linked()]})
        line = draft.lines[0].line
        self.assertEqual((line.line_id, line.failure_line_id, line.existing_test_id), ("AI-DVP-01", "AI-DFMEA-01", "DVP-08-COUPONS"))
        self.assertEqual((draft.lines[0].label, draft.findings), ("Sourced", ()))
        self.assertEqual(script.asked(0)["asked"][0]["failure_mode"], "The sheet cracks at the bend")
        self.assertEqual(set(draft.based_on), {"dfmea"})

    def test_a_new_test_without_a_limit_says_so(self):
        self.dfmea(crack_line())
        draft, _ = self.plan({"lines": [drafted()]})
        messages = {item.message for item in draft.lines[0].findings}
        self.assertLessEqual({"Limit not agreed.", "Sample count not agreed."}, messages)
        self.assertIsNone(draft.lines[0].line.limit)

    def test_a_limit_that_quotes_its_requirement_is_kept(self):
        self.dfmea(crack_line())
        draft, _ = self.plan({"lines": [drafted(limit=statement("No crack at a radius of 1 t", "SRB-MAT-004", BEND))]})
        self.assertEqual(draft.lines[0].line.limit.source_id, "SRB-MAT-004")

    def test_invented_values_are_refused(self):
        self.dfmea(crack_line())
        for number, (field, value) in enumerate((
                ("limit", statement("Crack shorter than 0.2 mm", "SRB-MAT-004", BEND)), ("limit", statement("No visible crack")),
                ("samples", statement("Five coupons", "SRB-MAT-004", BEND)), ("samples", statement("Several coupons")),
                ("setup", statement("Bend with 40 kN")), ("name", "Bend check at 90 degrees"))):
            with self.subTest(field=field, value=value):
                self.out.with_name("plan").rename(self.out.with_name(f"old{number}")) if self.out.with_name("plan").exists() else None
                bad = {"lines": [drafted(**{field: value})]}
                draft, script = self.plan(bad, bad, bad)
                self.assertEqual(draft.lines[0].label, "Needs fixing")
                self.assertTrue(any(f" {field}: " in note for note in script.asked(1)["problems"]))
                self.assertEqual([(item.check, item.where) for item in draft.findings], [("coverage", "AI-DFMEA-01")])

    def test_a_failure_mode_without_a_test_stays_open(self):
        self.dfmea(crack_line(), good_line())
        draft, script = self.plan({"lines": [linked()]}, {"lines": []}, {"lines": []})
        self.assertEqual([item["failure_line_id"] for item in script.asked(1)["asked"]], ["AI-DFMEA-02"])
        self.assertEqual([item.where for item in draft.findings], ["AI-DFMEA-02"])

    def test_the_link_must_verify_the_requirement(self):
        self.dfmea(crack_line())
        wrong = {"lines": [linked(test_id="DVP-16-CORROSION")]}
        draft, script = self.plan(wrong, {"lines": [linked()]})
        self.assertIn("does not verify any requirement", script.asked(1)["problems"][0])
        self.assertNotIn("DVP-16-CORROSION", script.calls[0][1]["properties"]["lines"]["items"]["properties"]["existing_test_id"]["enum"])
        self.assertEqual(draft.lines[0].attempts, 2)

    def test_extra_fields_and_broken_lines_are_sent_back(self):
        self.dfmea(crack_line())
        draft, script = self.plan({"lines": [{**linked(), "result": "PASS"}, None]}, {"lines": [linked()]})
        self.assertEqual(len(script.asked(1)["problems"]), 2)
        self.assertEqual(draft.lines[0].attempts, 2)

    def test_a_failure_mode_that_needs_fixing_gets_no_test(self):
        bad = {"lines": [good_line(failure_effect=statement("Severity 9"))], "no_failure_mode": []}
        self.run_with(bad, bad, bad)
        draft, script = self.plan()
        self.assertEqual((script.calls, draft.lines), ([], ()))

    def test_changed_wording_stops_the_plan(self):
        self.dfmea(crack_line())
        path = self.out / "dfmea_draft.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["source_sha256"]["requirement:SRB-MAT-004"] = "0" * 64
        path.write_text(json.dumps(saved), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "SRB-MAT-004 changed since"):
            self.plan()


if __name__ == "__main__":
    unittest.main()
