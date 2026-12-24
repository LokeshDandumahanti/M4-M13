"""The AI layer may only reword the engine's facts. No model is needed: replies are patched in."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from modules.ai_layer import check, draft

FACTS = ["floor_mount_hole: 99.97 % within the Ø0.5 mm position tolerance, PASS.",
         "track_mount_hole: 69.67 % within the Ø0.5 mm position tolerance, FAIL.",
         "Tightening torque 50 ± 5 N·m."]


class Check(unittest.TestCase):
    def test_a_faithful_sentence_passes(self):
        self.assertEqual(check("The floor_mount_hole passes with 99.97 % within Ø0.5 mm; the track_mount_hole fails "
                               "with 69.67 %. Tighten to 50 ± 5 N·m.", FACTS), [])

    def test_a_number_the_facts_do_not_state_is_refused(self):
        self.assertTrue(any("Number" in p for p in check("Tighten to 55 N·m.", FACTS)))

    def test_rounding_is_refused(self):
        self.assertTrue(any("Number" in p for p in check("The track_mount_hole fails with 70 %.", FACTS)))

    def test_a_turned_round_statement_is_refused(self):
        self.assertTrue(any("Negative" in p for p in check("The floor_mount_hole does not meet Ø0.5 mm.", FACTS)))

    def test_a_wrong_pass_is_refused(self):
        self.assertTrue(any("track_mount_hole" in p for p in check("The track_mount_hole passed.", FACTS)))

    def test_a_wrong_status_for_a_named_check_is_refused(self):
        facts = ["Tool access at bolt_hole_1: PASS.", "Mistake-proofing: FAIL."]
        self.assertTrue(check("Tool access and mistake-proofing failed.", facts))
        self.assertEqual(check("Tool access passes, while mistake-proofing fails.", facts), [])

    def test_a_sweeping_verdict_is_refused(self):
        self.assertTrue(any("Sweeping" in p for p in check("All holes were checked.", FACTS)))

    def test_a_list_is_refused(self):
        self.assertTrue(any("list" in p for p in check("- The floor_mount_hole passes.", FACTS)))


class Draft(unittest.TestCase):
    def test_no_model_keeps_the_rules_text(self):
        with patch("modules.ai_layer.query_ollama", return_value=(None, False)):
            result = draft("Summarise.", FACTS, "rules text", module="M13", step="summary")
        self.assertEqual((result["source"], result["text"]), ("rules", "rules text"))

    def test_a_bad_draft_keeps_the_rules_text_and_is_logged(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch("modules.ai_layer.query_ollama", return_value=("The track_mount_hole passed.", True)):
            result = draft("Summarise.", FACTS, "rules text", module="M13", step="summary", run=Path(folder))
            log = (Path(folder) / "ai_log.jsonl").read_text(encoding="utf-8")
        self.assertEqual(result["source"], "rules")
        self.assertIn("track_mount_hole passed", result["rejected"])
        self.assertIn('"deterministic_checks_passed": false', log)

    def test_a_good_draft_is_used(self):
        reply = "The floor_mount_hole passes with 99.97 % within Ø0.5 mm."
        with patch("modules.ai_layer.query_ollama", return_value=(reply, True)):
            result = draft("Summarise.", FACTS, "rules text", module="M13", step="summary")
        self.assertEqual((result["source"], result["text"]), ("model", reply))


if __name__ == "__main__":
    unittest.main()
