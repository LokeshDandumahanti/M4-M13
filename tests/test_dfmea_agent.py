"""The DFMEA agent fills gaps only, accounts for every requirement, and leaves the run as it was."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from core.project import load_project
from modules.agents.model_client import ModelReply, ModelUnavailable
from modules.agents.sources import NoWording
from scripts.draft import draft_dfmea
from tests.test_agent_runner import good_line, statement
from tests.test_draft_checks import FEATURES


class Paperwork:
    """Calls every asked requirement paperwork, except those it is given lines for."""
    def __init__(self, lines=(), stop_after=None):
        self.lines, self.asked, self.stop_after = {line["requirement_ids"][0]: line for line in lines}, [], stop_after

    def __call__(self, messages, schema, project, **options):
        asked = json.loads(messages[1]["content"])["asked"]
        self.asked += asked
        if self.stop_after is not None and len(self.asked) > self.stop_after:
            raise ModelUnavailable("The model did not answer: ConnectionError.")
        data = {"lines": [self.lines[r] for r in asked if r in self.lines],
                "no_failure_mode": [{"requirement_id": r, "kind": "document", "reason": "It asks for a document only."}
                                    for r in asked if r not in self.lines]}
        return ModelReply(json.dumps(data), data, None, "scripted", 0.1, {})


class DfmeaAgentTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.run_dir = self.root / "run"
        for name, content in (("m5_screening/screening_result.json", {"recommended_concept_id": "C6_located_L_3p0", "selected_concept_id": None}),
                              ("m4_concepts/C6_located_L_3p0_features.json", {"features": [f.model_dump(mode="json") for f in FEATURES]})):
            (self.run_dir / name).parent.mkdir(parents=True, exist_ok=True)
            (self.run_dir / name).write_text(json.dumps(content), encoding="utf-8")

    def draft(self, ask, project="seat_riser", out="draft"):
        # The saved inputs leave out DFMEA-11, so SRB-ASM-002 is still a gap to draft for.
        return draft_dfmea(load_project(project).with_saved_inputs(), self.run_dir, self.root / out, ask=ask, progress=lambda text: None)

    def test_every_requirement_is_accounted_for_and_only_gaps_are_asked(self):
        ask = Paperwork([good_line()])
        draft, report = self.draft(ask)
        states = {}
        for item in report["requirements"].values():
            states[item["state"]] = states.get(item["state"], 0) + 1
        self.assertEqual(states, {"existing": 30, "drafted": 1, "no_failure_mode": 63, "absent": 2})
        self.assertEqual(len(ask.asked), 64)
        self.assertEqual({key for key, item in report["requirements"].items() if item["state"] == "absent"}, {"SRB-CST-002", "SRB-CST-003"})
        self.assertEqual(draft.findings, ())

    def test_the_run_is_not_changed(self):
        def hashes():
            return {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in self.run_dir.rglob("*") if path.is_file()}
        before = hashes()
        self.draft(Paperwork())
        self.assertEqual(hashes(), before)

    def test_a_line_that_needs_fixing_leaves_its_requirement_open(self):
        _, report = self.draft(Paperwork([good_line(failure_effect=statement("Severity 9"))]))
        self.assertEqual(report["requirements"]["SRB-ASM-002"], {"state": "open", "note": "A drafted line needs fixing."})

    def test_a_model_that_stops_leaves_the_rest_open(self):
        draft, report = self.draft(Paperwork(stop_after=10))
        self.assertEqual((draft.status, report["status"]), ("INCOMPLETE", "INCOMPLETE"))
        states = [item["state"] for item in report["requirements"].values()]
        self.assertEqual(states.count("open") + states.count("no_failure_mode"), 64)
        self.assertGreater(states.count("open"), 50)

    def test_process_causes_become_supplier_questions(self):
        _, report = self.draft(Paperwork([good_line(cause_kind="process", failure_cause=statement("The slot is cut out of place"))]))
        self.assertEqual(len(report["supplier_questions"]), 1)
        self.assertIn("The slot is cut out of place", report["supplier_questions"][0]["question"])

    def test_no_draft_holds_a_rating(self):
        self.draft(Paperwork([good_line()]))
        text = (self.root / "draft" / "dfmea_draft.json").read_text(encoding="utf-8")
        for field in ('"severity"', '"occurrence"', '"action_priority"', '"rating"'):
            self.assertNotIn(field, text)

    def test_a_project_without_wording_stops_before_any_model_call(self):
        ask = Paperwork()
        with self.assertRaisesRegex(NoWording, "this project has no requirement wording"):
            self.draft(ask, "equipment_bracket")
        self.assertEqual(ask.asked, [])
        self.assertFalse((self.root / "draft").exists())


if __name__ == "__main__":
    unittest.main()
