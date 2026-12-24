"""The seat riser carries its requirements document's own words, checked against the requirements file."""

import json
import tempfile
import unittest
from pathlib import Path

from core.family import ConfigError
from core.project import ROOT, Project, load_project
from workbench.project_view import requirement_wording

PROJECT = ROOT / "projects" / "seat_riser" / "project.yaml"
WORDING = ROOT / "projects" / "seat_riser" / "requirement_wording.json"


class RequirementWordingTests(unittest.TestCase):
    def setUp(self):
        self.project = load_project("seat_riser")

    def changed(self, edit) -> None:
        """Load the project with an edited copy of the wording."""
        data = json.loads(WORDING.read_text(encoding="utf-8"))
        edit(data)
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for path in PROJECT.parent.glob("*.yaml"):
                (folder / path.name).write_bytes(path.read_bytes())
            copy = folder / "wording.json"
            copy.write_text(json.dumps(data), encoding="utf-8")
            text = PROJECT.read_text(encoding="utf-8")
            (folder / "project.yaml").write_text(
                text.replace("projects/seat_riser/requirement_wording.json", copy.as_posix()), encoding="utf-8")
            Project(folder / "project.yaml")

    def test_every_requirement_has_the_documents_wording(self):
        wording = self.project.wording
        self.assertEqual((len(wording.requirements), len(wording.assumptions)), (96, 25))
        self.assertIn("(20 g, 30 ms, forward and rearward", wording.requirements["SRB-REG-001"].text)
        missing = wording.requirements.keys() - self.project.requirements["requirements"].keys()
        self.assertEqual(missing, {"SRB-CST-002", "SRB-CST-003"})   # cost, left out of the requirements file

    def test_an_unedited_copy_loads(self):
        self.changed(lambda data: None)

    def test_wording_that_disagrees_is_refused(self):
        def edit(field, value):
            return lambda data: data["requirements"]["SRB-PER-001"].update({field: value})
        for change, message in ((edit("priority", "S"), "SRB-PER-001 priority"),
                                (edit("methods", ["A"]), "SRB-PER-001 methods"),
                                (edit("text", "No assumption named."), "SRB-PER-001 assumption_ids"),
                                (lambda data: data["requirements"].pop("SRB-PER-001"), "SRB-PER-001 has no wording"),
                                (lambda data: data.update(revision="C"), "revision differs")):
            with self.subTest(message), self.assertRaisesRegex(ConfigError, message):
                self.changed(change)

    def test_the_page_shows_what_a_limit_rests_on(self):
        shown = requirement_wording(self.project)
        self.assertEqual([item["id"] for item in shown["SRB-PER-006"]["assumptions"]], ["A15"])
        self.assertTrue(shown["SRB-PER-005"]["assumed_value"])
        self.assertFalse(shown["SRB-CST-002"]["in_run"])
        self.assertEqual(requirement_wording(load_project("equipment_bracket")), {})

    def test_the_wording_is_a_recorded_input(self):
        self.assertEqual([path.name for path in self.project.input_files()].count(WORDING.name), 1)


if __name__ == "__main__":
    unittest.main()
