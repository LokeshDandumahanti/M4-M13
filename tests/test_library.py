"""The research library: every record says how far it was read, and nothing in it is offered as a limit."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import library

ROW = {"id": "S1", "title": "Weld nut <guide>", "link": "https://example.org/a", "type": "Paper", "topic": "Bolts and joints",
       "parts": ["Fuel tank"], "read": library.READ, "says": "=2+2", "text": "text/a.txt", "file": "papers/a.pdf"}


class CatalogueTests(unittest.TestCase):
    def setUp(self):
        self.rows = library.load(library.CATALOGUE / "sources.jsonl")

    def test_every_source_has_a_link_a_topic_and_a_reading_state(self):
        self.assertGreater(len(self.rows), 1000)
        self.assertEqual(len({row["id"] for row in self.rows}), len(self.rows))
        for row in self.rows:
            self.assertTrue(row["link"].startswith("http") and row["title"] and row["topic"] and row["read"], row["id"])
            if row["says"]:
                self.assertTrue(row["used_for"] or row["read"] == library.READ, row["id"])   # a claim has a reader

    def test_published_ratings_stay_with_their_source(self):
        for row in library.load(library.CATALOGUE / "fmea_rows.jsonl"):
            self.assertTrue(row["source"] and row["link"].startswith("http") and row["nature"], row)

    def test_adding_checks_the_link_the_topic_and_repeats(self):
        topic = self.rows[0]["topic"]
        added = library.new_source(self.rows, title="New", link="https://example.org/new", topic=topic)
        self.assertEqual((added["read"], added["training_use"]), (library.NOT_READ, "ask first"))
        for link, name in (("javascript:alert(1)", topic), (self.rows[0]["link"], topic), ("https://example.org/new", "No such topic")):
            with self.assertRaises(ValueError):
                library.new_source(self.rows, title="New", link=link, topic=name)


class FolderTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)

    def test_words_must_be_on_one_page(self):
        (self.folder / "text").mkdir()
        (self.folder / "text" / "a.txt").write_text("weld nut\fedge distance of a Weld nut\fedge", encoding="utf-8")
        self.assertEqual(library.find_in_text([ROW], "weld edge", self.folder), [(ROW, [2])])
        self.assertEqual(library.find([ROW], "WELD guide", part="fuel"), [ROW])
        self.assertEqual(library.find([ROW], "weld", part="seat"), [])

    def test_the_page_and_table_are_safe_to_open(self):
        library.save(self.folder / "c" / "sources.jsonl", [{**ROW, "title": "</script><b>x"}])
        with patch.object(library, "CATALOGUE", self.folder / "c"):
            text = library.write_page(self.folder).read_text(encoding="utf-8")
        self.assertNotIn("</script><b>x", text)
        self.assertEqual(text.count("</script>"), 1)
        self.assertIn("'=2+2", (self.folder / "data" / "sources.csv").read_text(encoding="utf-8-sig"))
        self.assertEqual(json.loads((self.folder / "data" / "sources.jsonl").read_text(encoding="utf-8"))["says"], "=2+2")


if __name__ == "__main__":
    unittest.main()
