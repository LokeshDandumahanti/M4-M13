"""Only an engineer approves a drafted line, one at a time, and an approval holds only for the text it was given for."""

from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from modules.agents import review
from modules.agents.review import Decision, decide, review_view, reviewed_lines, write_part
from modules.agents.runner import load_role
from modules.agents.test_plan import draft_tests
from tests.test_agent_runner import DraftingCase, Script, good_line, statement
from tests.test_draft_checks import FEATURES, FIT
from tests.test_plan_agent import crack_line, linked

SOURCED = {name: statement("Feet cannot be fitted the wrong way", "SRB-ASM-002", FIT) for name in
           ("function", "failure_mode", "failure_effect", "failure_cause", "prevention", "detection")}


class ReviewCase(DraftingCase):
    def setUp(self):
        super().setUp()
        wording = " ".join(self.project.wording.requirements["SRB-ASM-003"].text.split()[:4])
        assumed = good_line("SRB-ASM-003", test_id=None, function=statement("Fit as the document asks", "SRB-ASM-003", wording),
                            prevention=statement("Clear access"), detection=statement("A trial fit"))
        bad = {**crack_line(), "failure_effect": statement("Severity 9")}
        reply = lambda *lines: {"lines": list(lines), "no_failure_mode": []}
        self.run_with(reply(good_line(**SOURCED), assumed), reply(bad), reply(bad), reply(bad),
                      asked=("SRB-ASM-002", "SRB-ASM-003", "SRB-MAT-004"))
        write_part(self.out, self.out.with_name("run"), "C6", FEATURES)
        self.sourced, self.assumed, self.refused = "AI-DFMEA-01", "AI-DFMEA-02", "AI-DFMEA-03"

    def decide(self, line_id, action, revision=0, **more):
        return decide(self.out, self.project, Decision(line_id=line_id, revision=revision, action=action, engineer="Engineer A", **more))

    def lines(self):
        return reviewed_lines(self.out, self.project)


class ReviewTests(ReviewCase):
    def test_nothing_starts_approved(self):
        self.assertEqual({item.state for item in self.lines().values()}, {"open"})
        self.assertEqual([self.lines()[i].label for i in (self.sourced, self.assumed, self.refused)], ["Sourced", "Assumption", "Needs fixing"])

    def test_a_sourced_line_is_approved_and_the_draft_is_not_touched(self):
        before = (self.out / "dfmea_draft.json").read_bytes()
        item = self.decide(self.sourced, "approve")
        self.assertEqual((item.state, item.history[0]["engineer"]), ("approved", "Engineer A"))
        self.assertEqual((self.out / "dfmea_draft.json").read_bytes(), before)
        self.assertEqual(self.lines()[self.assumed].state, "open")

    def test_a_refused_line_cannot_be_approved(self):
        with self.assertRaisesRegex(ValueError, "cannot be approved"):
            self.decide(self.refused, "approve", note="I insist")
        self.assertEqual(self.lines()[self.refused].history, [])

    def test_an_assumption_and_a_rejection_need_a_note(self):
        for line_id, action in ((self.assumed, "approve"), (self.sourced, "reject")):
            with self.subTest(action), self.assertRaisesRegex(ValueError, "Write why"):
                self.decide(line_id, action, note="  ")
        self.assertEqual(self.decide(self.assumed, "approve", note="Seen on similar parts").state, "approved")
        self.assertEqual(self.decide(self.sourced, "reject", note="Not possible here").state, "rejected")

    def test_an_edit_reopens_the_line_and_is_checked_again(self):
        self.decide(self.sourced, "approve")
        claim = {"text": "The foot carries 40 kN", "source_kind": "requirement", "source_id": "SRB-ASM-002", "quote": FIT}
        item = self.decide(self.sourced, "edit", 1, changes={"function": claim})
        self.assertEqual((item.state, item.label, item.edited), ("open", "Needs fixing", True))
        with self.assertRaisesRegex(ValueError, "cannot be approved"):
            self.decide(self.sourced, "approve", 2)

    def test_an_engineers_own_statement_carries_the_name_from_the_decision(self):
        claim = {"text": "The occupant sits too high", "source_kind": "engineer", "source_id": "Someone else", "quote": ""}
        item = self.decide(self.refused, "edit", changes={"failure_effect": claim})
        self.assertEqual(item.line.failure_effect.source_id, "Engineer A")
        self.assertNotEqual(item.label, "Needs fixing")

    def test_an_edit_cannot_add_a_rating_or_change_the_id(self):
        for changes in ({"severity": 9}, {"line_id": "AI-DFMEA-09"}, {}, {"function": {"text": ""}}):
            with self.subTest(changes), self.assertRaises(ValueError):
                self.decide(self.sourced, "edit", changes=changes)
        self.assertFalse((self.out / "review.json").exists())

    def test_a_second_tab_cannot_overwrite_a_newer_decision(self):
        self.decide(self.sourced, "reject", note="Wrong")
        with self.assertRaisesRegex(ValueError, "changed since"):
            self.decide(self.sourced, "approve", 0)
        self.assertEqual(self.lines()[self.sourced].state, "rejected")

    def test_changed_wording_lapses_the_approval(self):
        self.decide(self.sourced, "approve")
        whole = review.SourceBook.from_project

        def changed(*args, **kwargs):
            book = whole(*args, **kwargs)
            key = next(key for key, item in book.sources.items() if item.id == "SRB-ASM-002" and item.kind == "requirement")
            source = book.sources[key]
            book.sources[key] = type(source)(**{**vars(source), "text": source.text + " Revised."})
            return book
        with patch.object(review.SourceBook, "from_project", changed):
            self.assertEqual(self.lines()[self.sourced].state, "lapsed")
        self.assertEqual(self.lines()[self.sourced].state, "approved")

    def test_a_changed_draft_line_lapses_the_approval(self):
        self.decide(self.sourced, "approve")
        path = self.out / "dfmea_draft.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["lines"][0]["line"]["failure_mode"]["text"] = "Feet fit both ways"
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.lines()[self.sourced].state, "lapsed")

    def test_a_test_approval_lapses_with_its_failure_mode(self):
        plans = [{"lines": [linked(line_id, "DVP-18-FITUP", purpose=statement("Trial fit", "DVP-18-FITUP", "Verify correct orientation only"))
                            for line_id in (self.sourced, self.assumed)]}]
        draft_tests(load_role("test_plan"), self.book, self.out, self.project, self.out / "dfmea_draft.json", ask=Script(*plans, *[{"lines": []}] * 2))
        self.assertEqual(self.decide("AI-DVP-01", "approve").state, "approved")
        claim = {"text": "Feet fit in either way", "source_kind": "requirement", "source_id": "SRB-ASM-002", "quote": FIT}
        self.decide(self.sourced, "edit", changes={"failure_mode": claim})
        self.assertEqual(self.lines()["AI-DVP-01"].state, "lapsed")

    def test_a_rejected_line_leaves_its_requirement_open(self):
        self.assertEqual(review_view(self.out, self.project)["coverage"]["SRB-ASM-002"]["state"], "drafted")
        self.decide(self.sourced, "reject", note="Not possible here")
        self.assertEqual(review_view(self.out, self.project)["coverage"]["SRB-ASM-002"]["state"], "open")

    def test_the_page_lists_refused_lines_first_with_their_sources(self):
        view = review_view(self.out, self.project)
        self.assertEqual([item["line"]["line_id"] for item in view["lines"]], [self.refused, self.assumed, self.sourced])
        self.assertIn(FIT, view["lines"][2]["claims"]["function"]["source_text"])


class ServerTests(ReviewCase):
    def setUp(self):
        super().setUp()
        from workbench import server
        root = self.out.parent / "runs"
        (root / "drafts").mkdir(parents=True)
        self.out = self.out.rename(root / "drafts" / "one")
        runs = patch.object(server, "RUNS", root)
        runs.start()
        self.addCleanup(runs.stop)
        self.server = server.WorkbenchServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def call(self, path, body=None):
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}",
                                         json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_the_server_applies_the_same_rules(self):
        body = {"line_id": self.refused, "revision": 0, "action": "approve", "engineer": "Engineer A", "note": "Go"}
        status, reply = self.call("/api/drafts/one/decision", body)
        self.assertEqual((status, "cannot be approved" in reply["error"]), (400, True))
        self.assertEqual(self.call("/api/drafts/one/decision", {**body, "line_id": self.sourced, "engineer": " "})[0], 400)
        self.assertEqual(self.call("/api/drafts/one/decision", {**body, "line_id": self.sourced, "approve_all": True})[0], 400)
        status, view = self.call("/api/drafts/one/decision", {**body, "line_id": self.sourced})
        self.assertEqual((status, {item["line"]["line_id"]: item["state"] for item in view["lines"]}[self.sourced]), (201, "approved"))
        self.assertEqual(self.call("/api/drafts")[1][0]["name"], "one")
        for name in ("..", "missing", "..%2F..%2Fone"):
            self.assertEqual(self.call(f"/api/drafts/{name}")[0], 404)


if __name__ == "__main__":
    unittest.main()
