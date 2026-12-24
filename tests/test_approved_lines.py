"""A run uses only lines that an engineer approved, and only while the approval still holds."""

from __future__ import annotations

import hashlib
import json
import unittest
from argparse import ArgumentParser, Namespace
from types import SimpleNamespace
from unittest.mock import patch

from core.project import APPROVED_LINES, load_project, run_project
from modules.agents.approved import confirm_for_part, export_approved, write_approved
from modules.agents.review import SourceBook
from modules.agents.runner import load_role
from modules.agents.test_plan import draft_tests
from modules.m6_dfmea.dfmea_generator import generate_dfmea
from modules.m6_dfmea.review import propose_review_ratings
from modules.m7_dvp.dvp_generator import generate_dvp_from_spec
from tests.test_agent_runner import Script, statement
from tests.test_draft_checks import FEATURES
from tests.test_draft_review import ReviewCase
from tests.test_plan_agent import drafted, linked
from workbench.server import WorkbenchServer

KINDS = {item.kind for item in FEATURES}


class ApprovedCase(ReviewCase):
    """One sourced line with a planned test, and one assumption with a new test."""
    def setUp(self):
        super().setUp()
        fit = linked(self.sourced, "DVP-18-FITUP", purpose=statement("Trial fit", "DVP-18-FITUP", "Verify correct orientation only"))
        new = {**drafted(), "failure_line_id": self.assumed}
        draft_tests(load_role("test_plan"), self.book, self.out, self.project, self.out / "dfmea_draft.json",
                    ask=Script({"lines": [fit, new]}))
        self.file = self.out / "approved.json"

    def approve(self, *line_ids):
        for line_id in line_ids:
            self.decide(line_id, "approve", note="Reviewed")

    def approve_all(self):
        self.approve(self.sourced, self.assumed, "AI-DVP-01", "AI-DVP-02")
        write_approved(self.out, self.project, self.file)
        return self.project.with_approved(self.file)

    def change(self, edit):
        data = json.loads(self.file.read_text(encoding="utf-8"))
        edit(data)
        self.file.write_text(json.dumps(data), encoding="utf-8")


class ExportTests(ApprovedCase):
    def test_only_approved_lines_are_saved(self):
        self.approve(self.sourced)
        self.assertEqual([item.line.line_id for item in export_approved(self.out, self.project).lines], [self.sourced])

    def test_nothing_approved_saves_nothing(self):
        with self.assertRaisesRegex(ValueError, "No failure mode is approved"):
            write_approved(self.out, self.project, self.file)
        self.assertFalse(self.file.exists())

    def test_a_failure_mode_without_a_test_is_named(self):
        self.approve(self.assumed)
        with self.assertRaisesRegex(ValueError, f"{self.assumed} has no approved test"):
            export_approved(self.out, self.project)

    def test_a_lapsed_line_is_named(self):
        self.approve(self.sourced, "AI-DVP-01")
        self.decide(self.sourced, "reject", 1, note="No")
        with self.assertRaisesRegex(ValueError, "No failure mode|AI-DVP-01"):
            export_approved(self.out, self.project)


class LoadTests(ApprovedCase):
    def test_the_projects_own_rows_come_first_and_stay_the_same(self):
        project = self.approve_all()
        concept = SimpleNamespace(parameters=project.reference_concept())
        before = generate_dfmea(concept, project=self.project, feature_kinds=KINDS)
        rows = generate_dfmea(concept, project=project, feature_kinds=KINDS)
        self.assertEqual(rows[:len(before)], before)
        added = rows[len(before):]
        self.assertEqual([row.item_id for row in added], [self.sourced, self.assumed])
        for row in added:
            self.assertEqual((row.severity, row.occurrence, row.detection, row.special_characteristic), (None, None, None, "None"))
            self.assertIsNone(propose_review_ratings(row.model_dump(), project))
        self.assertEqual([row.linked_dvp_id for row in added], ["DVP-18-FITUP", "AI-DVP-02"])

        plain, plan = (generate_dvp_from_spec(item, feature_kinds=KINDS, dfmea_rows=data)
                       for item, data in ((self.project, before), (project, rows)))
        self.assertEqual(plan.cae_load_cases, plain.cae_load_cases)
        self.assertEqual(plan.physical_tests, plain.physical_tests)
        self.assertEqual(plan.planned_verification[:-1], plain.planned_verification)
        test = plan.planned_verification[-1]
        self.assertEqual((test.dvp_id, test.sample_plan, test.evidence_status), ("AI-DVP-02", "Sample count not agreed", "PLANNED"))
        self.assertTrue(test.acceptance_criterion.endswith("Limit not agreed."))

    def test_the_m6_gate_stays_closed_until_a_person_rates_the_new_rows(self):
        run = self.out.parent / "gate"
        for name in ("m5_screening", "m6_dfmea"):
            (run / name).mkdir(parents=True)
        (run / "gate_approvals.json").write_text("[]", encoding="utf-8")
        (run / "run_manifest.json").write_text('{"artifacts": []}', encoding="utf-8")
        (run / "ai_log.jsonl").write_text('{"module_id": "M6"}\n', encoding="utf-8")
        (run / "m5_screening/screening_result.json").write_text('{"selected_concept_id": "C6"}', encoding="utf-8")
        rows = [row.model_dump() for row in generate_dfmea(SimpleNamespace(parameters=self.project.reference_concept()),
                                                           project=self.approve_all(), feature_kinds=KINDS)]
        (run / "m6_dfmea/C6_dfmea.json").write_text(json.dumps(rows), encoding="utf-8")
        server, body = SimpleNamespace(active_run=lambda: None), {"stage": "M6", "engineer": "Engineer A", "decision": "reviewed"}
        rated = {"review_status": "ENGINEER_REVIEWED", "action_priority": "M"}
        history = {row["item_id"]: [rated] for row in rows if not row["item_id"].startswith("AI-")}
        for missing in ({}, {"review_status": "ENGINEER_REVIEWED", "action_priority": None}):
            history |= {self.sourced: [rated], self.assumed: [missing]}
            (run / "m6_dfmea/C6_reviews.json").write_text(json.dumps(history), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "each DFMEA failure mode"):
                WorkbenchServer.save_review(server, run, body)
        history[self.assumed] = [rated]
        (run / "m6_dfmea/C6_reviews.json").write_text(json.dumps(history), encoding="utf-8")
        self.assertEqual(WorkbenchServer.save_review(server, run, body)["M6"][0]["decision"], "reviewed")

    def test_the_cached_project_is_not_changed(self):
        self.approve_all()
        self.assertIsNone(load_project().approved)
        self.assertEqual(load_project().approved_tests, ())

    def test_a_tampered_file_stops_the_load_and_names_the_line(self):
        self.approve_all()
        good = self.file.read_text(encoding="utf-8")
        for name, edit, message in (
                ("decision", lambda data: data["lines"][0]["decision"].update(action="reject"), "AI-DFMEA-01 is not approved"),
                ("engineer", lambda data: data["lines"][0]["decision"].update(engineer=" "), "AI-DFMEA-01 is not approved"),
                ("wording", lambda data: data["lines"][1]["line"]["failure_mode"].update(text="Something else"), "AI-DFMEA-02: the approval"),
                ("its test", lambda data: data["lines"][3]["line"]["setup"].update(text="Hold it"), "AI-DVP-02: the approval"),
                ("twice", lambda data: data["lines"].append(data["lines"][0]), "twice"),
                ("rating", lambda data: data["lines"][0]["line"].update(severity=9), "cannot be read"),
                ("project", lambda data: data.update(project="equipment_bracket"), "not an approved file")):
            with self.subTest(name):
                self.file.write_text(good, encoding="utf-8")
                self.change(edit)
                with self.assertRaisesRegex(ValueError, message):
                    self.project.with_approved(self.file)

    def test_changed_wording_stops_the_load(self):
        self.approve_all()
        whole = SourceBook.from_project

        def changed(*args, **kwargs):
            book = whole(*args, **kwargs)
            source = book.sources[("requirement", "SRB-ASM-002")]
            book.sources[("requirement", "SRB-ASM-002")] = type(source)(**{**vars(source), "text": source.text + " Revised."})
            return book
        with patch.object(SourceBook, "from_project", changed), self.assertRaisesRegex(ValueError, "AI-DFMEA-01: the approval no longer"):
            self.project.with_approved(self.file)

    def test_a_line_about_part_data_holds_only_for_that_part(self):
        book = SourceBook.from_project(self.project, FEATURES)
        part = next(item for item in book.of_kind("part") if item.id == FEATURES[0].tag)
        claim = {"text": "A hole that fits its bolt", "source_kind": "part", "source_id": part.id, "quote": part.text}
        self.decide(self.sourced, "edit", changes={"prevention": claim})
        self.decide(self.sourced, "approve", 1, note="Reviewed")
        write_approved(self.out, self.project, self.file)
        project = self.project.with_approved(self.file)
        self.assertEqual(confirm_for_part(project, FEATURES, None), [self.sourced])
        other = [FEATURES[0].model_copy(update={"size_mm": FEATURES[0].size_mm + 1}), *FEATURES[1:]]
        with self.assertRaisesRegex(ValueError, "AI-DFMEA-01: the approval no longer"):
            confirm_for_part(project, other, None)

    def test_a_saved_run_reopens_with_its_own_copy(self):
        project = self.approve_all()
        run = self.out.parent / "saved"
        run.mkdir()
        (run / APPROVED_LINES).write_bytes(project.approved_bytes)
        lines = {"file": APPROVED_LINES, "sha256": hashlib.sha256(project.approved_bytes).hexdigest()}
        (run / "run_manifest.json").write_text(json.dumps({"project": {"id": project.id, "saved_inputs": project.saved_inputs, "approved_lines": lines}}), encoding="utf-8")
        self.file.unlink()
        self.assertEqual(run_project(run).failure_modes, project.failure_modes)
        (run / APPROVED_LINES).write_bytes(project.approved_bytes + b" ")
        with self.assertRaisesRegex(ValueError, "changed since this run"):
            run_project(run)

    def test_a_bad_file_stops_the_command_before_a_run_starts(self):
        from scripts.run_project import run
        self.approve_all()
        self.change(lambda data: data["lines"][0]["decision"].update(action="reject"))
        args = Namespace(out=self.out.parent / "never", solve=None, with_approved=self.file)
        parser = ArgumentParser()
        with patch.object(parser, "error", side_effect=SystemExit) as error, self.assertRaises(SystemExit):
            run(parser, args, self.project)
        self.assertIn("AI-DFMEA-01 is not approved", error.call_args[0][0])
        self.assertFalse(args.out.exists())


if __name__ == "__main__":
    unittest.main()
