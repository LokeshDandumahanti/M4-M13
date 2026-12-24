"""A public record is evidence only after a person accepts it, and only while its text stays the same."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.project import load_project
from modules.agents import sources
from modules.agents.checks import check_line
from modules.agents.draft import Claim, DfmeaLine
from modules.agents.sources import RECALLS, SourceBook
from scripts.fetch_recalls import accept, merge, records
from tests.test_agent_runner import good_line
from tests.test_draft_checks import FEATURES

TEXT = "THE BOLTS THAT HOLD THE SEAT TRACK MAY BE LOOSE."


def row(campaign="10V001000", component="SEATS", text=TEXT, kind="V", make="MAKER"):
    fields = [""] * 29
    fields[1], fields[2], fields[6], fields[10], fields[15], fields[19], fields[20] = campaign, make, component, kind, "20100601", text, "INJURY."
    return "\t".join(fields)


class FilterTests(unittest.TestCase):
    def test_only_records_about_how_a_seat_is_held_are_kept(self):
        kept = records([row(), row("A", "SEATS:FRONT ASSEMBLY:SEAT HEATER/COOLER"), row("B", "AIR BAGS"), row("C", kind="C"),
                        row("D", text="THE SEAT FABRIC MAY BURN."), row("E", "SEAT BELTS:FRONT:ANCHORAGE"), "short\tline"])
        self.assertEqual(sorted(kept), ["10V001000", "E"])
        self.assertEqual((kept["E"]["date"], kept["E"]["text"], kept["E"]["accepted"]), ("2010-06-01", TEXT, None))

    def test_one_campaign_gives_one_record(self):
        self.assertEqual(len(records([row(make="ONE"), row(make="TWO")])), 1)

    def test_a_refresh_keeps_acceptances_and_adds_none(self):
        old = records([row()])
        accept({"records": old}, "10V001000", "Engineer A", "Same joint")
        new = merge(old, records([row(), row("10V002000")]))
        self.assertEqual((new["10V001000"]["accepted"]["engineer"], new["10V002000"]["accepted"]), ("Engineer A", None))

    def test_an_acceptance_needs_a_name_and_a_reason(self):
        data = {"records": records([row()])}
        for engineer, note in ((" ", "Why"), ("Engineer A", "")):
            with self.assertRaises(ValueError):
                accept(data, "10V001000", engineer, note)
        with self.assertRaises(ValueError):
            accept(data, "10V009000", "Engineer A", "Why")
        self.assertIsNone(data["records"]["10V001000"]["accepted"])


class CitingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "recalls.json"
        self.data = {"projects": ["seat_riser"], "source": "test", "records": records([row()])}

    def book(self, project="seat_riser"):
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        with patch.object(sources, "RECALLS", self.path):
            return SourceBook.from_project(load_project(project), FEATURES)

    def cite(self, book):
        line = good_line()
        claims = {name: {"text": item["text"], "source_kind": "none"} for name, item in line.items() if isinstance(item, dict)}
        claims["failure_cause"] = {"text": "The bolts are loose", "source_kind": "public_record", "source_id": "10V001000",
                                   "quote": "THE BOLTS THAT HOLD THE SEAT TRACK MAY BE LOOSE"}
        return [item for item in check_line(DfmeaLine(**{**line, **{k: Claim(**v) for k, v in claims.items()}}, line_id="AI-DFMEA-01"), book)
                if item.where == "failure_cause" and item.level == "error"]

    def test_a_waiting_record_cannot_be_cited(self):
        book = self.book()
        self.assertEqual(book.of_kind("public_record"), [])
        self.assertTrue(self.cite(book))

    def test_an_accepted_record_can_be_cited_until_its_text_changes(self):
        accept(self.data, "10V001000", "Engineer A", "Same joint")
        self.assertEqual(self.cite(self.book()), [])
        self.data["records"]["10V001000"]["text"] += " REVISED."
        self.assertTrue(self.cite(self.book()))

    def test_another_project_does_not_get_the_records(self):
        accept(self.data, "10V001000", "Engineer A", "Same joint")
        self.data["projects"] = ["equipment_bracket"]
        self.assertEqual(self.book().of_kind("public_record"), [])

    def test_the_saved_file_holds_no_acceptance_without_a_name(self):
        if RECALLS.is_file():
            for key, item in json.loads(RECALLS.read_text(encoding="utf-8"))["records"].items():
                self.assertTrue(item["accepted"] is None or item["accepted"]["engineer"].strip(), key)


if __name__ == "__main__":
    unittest.main()
