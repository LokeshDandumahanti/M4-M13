"""Every rule, limit, load, failure mode, test and method states where it comes from, or states that it has no source."""

from __future__ import annotations

import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

import yaml

from core.basis import NAME, Record, Source, basis_report, level_of, project_items, read_basis
from core.family import ConfigError
from core.project import PROJECTS, available_projects, load_project
from modules.basis_report import JSON_NAME, format_basis, run_checks, write_run_basis
from modules.m5_screening.scoring import check_ranking, criterion_weights, smallest_flip
from modules.m6_dfmea.dfmea_generator import calculate_action_priority
from modules.m6_dfmea.priority_table import published_priority, starting_priorities
from modules.m7_dvp.samples import sample_check, samples_needed, shown_reliability
from schemas.pipeline import ConceptScore, ScreeningResult
from scripts.export_priority_table import PAGE, priority_page
from workbench.basis_view import run_basis


def source(kind="standard", read="full"):
    return Source(title="A source", kind=kind, read=read)


class LevelTests(unittest.TestCase):
    def level(self, fit="direct", **fields):
        return level_of(Record(fit=fit, sources=("a",), says="It says so."), {"a": source(**fields)})

    def test_only_an_opened_strong_source_for_this_very_item_backs_it(self):
        self.assertEqual(self.level(), "BACKED")
        self.assertEqual(self.level(read="part"), "BACKED")
        self.assertEqual(self.level(read="extract"), "PARTLY")
        self.assertEqual(self.level(fit="similar"), "PARTLY")
        for kind in ("guide", "design_study", "oem_document"):
            self.assertEqual(self.level(kind=kind), "PARTLY")

    def test_a_value_the_document_calls_assumed_is_never_backed(self):
        record = Record(fit="direct", sources=("a",), says="It says so.", assumptions=("A1",))
        self.assertEqual(level_of(record, {"a": source()}), "PARTLY")

    def test_a_missing_source_or_record_is_never_backed(self):
        self.assertEqual(level_of(Record(gap="Nobody knows."), {}), "NONE")
        self.assertEqual(level_of(None, {}), "NO_RECORD")

    def test_a_difference_from_the_source_comes_first(self):
        record = Record(fit="direct", sources=("a",), says="10 mm.", differs="We use 12 mm.")
        self.assertEqual(level_of(record, {"a": source()}), "DIFFERS")

    def test_an_incomplete_record_is_refused(self):
        for fields in ({}, {"sources": ("a",), "says": "x"}, {"fit": "direct", "sources": ("a",)}, {"fit": "direct", "gap": "x"},
                       {"gap": "x", "differs": "y"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                Record(**fields)

    def test_a_level_cannot_be_typed_in(self):
        with self.assertRaises(ValueError):
            Record(gap="x", level="BACKED")


class ProjectBasisTests(unittest.TestCase):
    def test_every_item_of_every_project_has_a_record(self):
        projects, problems = available_projects()
        self.assertEqual(problems, {})
        for project in projects:
            with self.subTest(project=project.id):
                report = basis_report(project)
                self.assertEqual([row["id"] for row in report["items"] if row["level"] == "NO_RECORD"], [])
                self.assertEqual(len({row["id"] for row in report["items"]}), len(report["items"]))
                self.assertEqual(sum(sum(count.values()) for count in report["counts"].values()), len(report["items"]))

    def test_saved_inputs_list_only_the_failure_modes_they_kept(self):
        project = load_project("seat_riser")
        saved = project.with_saved_inputs()
        left_out = {mode.item_id for mode in project.failure_modes.modes} - {mode.item_id for mode in saved.failure_modes.modes}
        self.assertTrue(left_out)
        names = [row["name"].split()[0] for row in basis_report(saved)["items"] if row["id"].startswith("mode.")]
        self.assertEqual(names, [mode.item_id for mode in saved.failure_modes.modes])
        # Only saved inputs may leave a mode out. In a normal run a missing one is still an error.
        saved.saved_inputs = False
        with self.assertRaises(KeyError):
            basis_report(saved)

    def test_a_project_has_no_record_of_something_it_does_not_have(self):
        for project in available_projects()[0]:
            own = yaml.safe_load((project.folder / NAME).read_text(encoding="utf-8"))["items"]
            self.assertEqual(set(own) - {item.id for item in project_items(project)}, set(), project.id)

    def test_every_source_is_used(self):
        used, listed = set(), set()
        for project in available_projects()[0]:
            basis = read_basis(project)
            listed |= set(basis.sources)
            used |= {name for record in basis.items.values() for name in record.sources}
        self.assertEqual(listed - used, set())

    def test_the_project_record_replaces_the_pack_record(self):
        project = load_project("seat_riser")
        rows = {row["id"]: row for row in basis_report(project)["items"]}
        self.assertEqual(rows["cae.bolt_clamp"]["level"], "PARTLY")
        self.assertIn("M10 washer", rows["cae.bolt_clamp"]["says"])

    def test_values_the_document_does_not_give_are_marked(self):
        project = load_project("seat_riser")
        marked = read_basis(project).not_from_document
        self.assertEqual(set(marked) - {item.id for item in project_items(project)}, set())
        rows = {row["id"]: row for row in basis_report(project)["items"]}
        self.assertIn("washer", rows["cae.bolt_clamp"]["not_from_document"])
        self.assertEqual(rows["limit.first_mode"]["not_from_document"], "")
        self.assertIn("**Not from the RFQ.**", format_basis(basis_report(project)))

    def test_an_older_run_is_marked_only_where_its_value_is_unchanged(self):
        report = basis_report(load_project("seat_riser"))
        for row in report["items"]:
            del row["not_from_document"]
            if row["id"] == "cae.bolt_clamp":
                row["value"] = "12 mm radius"
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / JSON_NAME).write_text(json.dumps(report), encoding="utf-8")
            rows = {row["id"]: row for row in run_basis(Path(folder))["items"]}
        self.assertEqual(rows["cae.bolt_clamp"]["not_from_document"], "")
        self.assertTrue(rows["load.LC4"]["not_from_document"])

    def test_the_documents_own_assumption_is_shown(self):
        rows = {row["id"]: row for row in basis_report(load_project("seat_riser"))["items"]}
        self.assertEqual([item["id"] for item in rows["load.PER_FATIGUE"]["assumed"]], ["A13"])


class CopiedProjectTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "seat_riser"
        shutil.copytree(PROJECTS / "seat_riser", self.folder)

    def change(self, edit):
        path = self.folder / NAME
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        edit(data)
        path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
        return load_project(self.folder / "project.yaml")

    def test_a_deleted_record_shows_as_missing(self):
        project = self.change(lambda data: data["items"].pop("load.LC1"))
        row = next(row for row in basis_report(project)["items"] if row["id"] == "load.LC1")
        self.assertEqual((row["level"], bool(row["gap"])), ("NO_RECORD", True))

    def test_wrong_records_are_refused(self):
        def set_field(name, value):
            return lambda data: data["items"]["load.LC1"].update({name: value})
        for edit, reason in ((set_field("sources", ["nowhere"]), "unknown source 'nowhere'"),
                             (set_field("assumptions", ["A99"]), "no assumption A99"),
                             (lambda data: data["sources"].update(ssab_355mc=data["sources"]["is15546"]), "already in the family pack")):
            with self.subTest(reason=reason):
                shutil.copy(PROJECTS / "seat_riser" / NAME, self.folder / NAME)
                with self.assertRaisesRegex(ConfigError, reason):
                    read_basis(self.change(edit))


def score(name, mass, stress=20.0, status="ELIGIBLE", points=80.0):
    return ConceptScore(concept_id=name, mass_g=mass, dfm_pass=True, coarse_max_von_mises_MPa=stress, coarse_first_mode_Hz=25.0,
                        coarse_vertical_stiffness_kN_mm=6.0, coarse_fore_aft_stiffness_kN_mm=3.0, weighted_score=points,
                        gate_status=status, ai_rationale="")


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.project = load_project("seat_riser")

    def check(self, *scores):
        return check_ranking(ScreeningResult(scores=list(scores), recommended_concept_id=scores[0].concept_id), self.project)

    def test_one_passing_concept_is_no_comparison(self):
        result = self.check(score("A", 280), score("B", 200, status="FLAGGED"), score("C", 200, status="NOT_EVALUATED"))
        self.assertEqual((result["status"], result["passed"], result["dropped"]), ("NO_COMPARISON", ["A"], 2))
        self.assertIn("compared nothing", result["findings"][0])

    def test_no_passing_concept_is_said_plainly(self):
        result = self.check(score("A", 280, status="FLAGGED"))
        self.assertEqual((result["status"], result["passed"]), ("NO_COMPARISON", []))
        self.assertIn("no ranking", result["findings"][0])

    def test_close_and_clear_scores_are_told_apart(self):
        self.assertEqual(self.check(score("A", 280), score("B", 284, points=77.0))["status"], "CLOSE")
        self.assertEqual(self.check(score("A", 280), score("B", 284, points=76.0))["status"], "CLEAR")

    def test_the_flip_really_brings_the_two_level(self):
        weights = criterion_weights(self.project.screening_model)
        self.assertAlmostEqual(sum(weights.values()), 1.0)
        lead = {"dfm": 0.0, "mass": 40.0, "stress": -30.0, "stiffness": 0.0, "modal": 0.0}
        flip = smallest_flip(weights, lead)
        rest = (1 - flip["to"]) / (1 - flip["from"])
        changed = {name: flip["to"] if name == flip["criterion"] else weight * rest for name, weight in weights.items()}
        self.assertAlmostEqual(sum(changed.values()), 1.0)
        self.assertAlmostEqual(sum(changed[name] * lead[name] for name in lead), 0.0)

    def test_a_tie_without_one_weight_is_not_a_negative_zero(self):
        weights = criterion_weights(self.project.screening_model)
        flip = smallest_flip(weights, {"dfm": 0.0, "mass": 0.7, "stress": 0.0, "stiffness": 0.0, "modal": 0.0})
        self.assertEqual(flip["criterion"], "mass")
        self.assertEqual(f"{flip['to']:.0%}", "0%")

    def test_a_concept_that_leads_everywhere_cannot_be_overtaken(self):
        weights = criterion_weights(self.project.screening_model)
        self.assertIsNone(smallest_flip(weights, {"dfm": 1.0, "mass": 40.0, "stress": 3.0, "stiffness": 2.0, "modal": 2.0}))


class PriorityTests(unittest.TestCase):
    def test_values_read_from_both_published_copies(self):
        for ratings, letter in {(10, 10, 1): "H", (10, 4, 1): "M", (9, 2, 7): "H", (9, 3, 6): "M", (9, 1, 10): "L", (8, 4, 5): "M",
                                (8, 4, 4): "M", (7, 6, 1): "M", (7, 2, 5): "M", (7, 2, 4): "L", (6, 5, 6): "L", (6, 5, 7): "M",
                                (4, 8, 5): "H", (4, 8, 4): "M", (3, 8, 5): "M", (3, 8, 4): "L", (3, 7, 10): "L", (1, 10, 10): "L"}.items():
            self.assertEqual(published_priority(*ratings), letter, ratings)

    def test_priority_never_falls_when_a_rating_rises(self):
        rank = "LMH".index
        for s in range(1, 11):
            for o in range(1, 11):
                for d in range(1, 11):
                    here = rank(published_priority(s, o, d))
                    for worse in ((s + 1, o, d), (s, o + 1, d), (s, o, d + 1)):
                        if max(worse) <= 10:
                            self.assertGreaterEqual(rank(published_priority(*worse)), here, (s, o, d, worse))

    def test_suggestions_follow_the_table_and_a_mode_without_ratings_gets_none(self):
        found = starting_priorities(load_project("seat_riser"))
        rows = {row["item_id"]: row["priority"] for row in found["rows"]}
        self.assertEqual((rows["DFMEA-04"], rows["DFMEA-06"], rows["DFMEA-08"]), ("L", "M", "M"))
        self.assertEqual(found["unrated"], ["DFMEA-11", "DFMEA-12", "DFMEA-13", "DFMEA-14"])
        self.assertNotIn("DFMEA-11", rows)
        self.assertEqual(calculate_action_priority(8, 4, 4), "M")
        self.assertEqual(calculate_action_priority(8, None, 4), "PENDING_REVIEW")

    def test_the_readable_page_is_up_to_date(self):
        self.assertEqual(PAGE.read_text(encoding="utf-8"), priority_page(load_project("seat_riser")),
                         "Run python -m scripts.export_priority_table")

    def test_ratings_outside_the_scale_are_refused(self):
        for ratings in ((0, 5, 5), (5, 11, 5)):
            with self.assertRaises(ValueError):
                published_priority(*ratings)


class SampleTests(unittest.TestCase):
    def test_the_known_sample_counts(self):
        self.assertEqual((samples_needed(0.90, 0.90), samples_needed(0.95, 0.95)), (22, 59))
        self.assertGreaterEqual(shown_reliability(22), 0.90)
        self.assertLess(shown_reliability(21), 0.90)
        for bad in (lambda: shown_reliability(0), lambda: samples_needed(1.0), lambda: shown_reliability(3, 1.0)):
            with self.assertRaises(ValueError):
                bad()

    def test_a_test_without_a_count_is_named(self):
        test = {"dvp_id": "T1", "name": "Pull", "sample_size": 3}
        report = sample_check({"physical_tests": [test, {**test, "dvp_id": "T2", "sample_size": 0}],
                               "planned_verification": [{"dvp_id": "P1", "name": "Sled", "sample_plan": "Per agency"},
                                                        {"dvp_id": "P2", "name": "Coupons", "sample_plan": "5 per batch"}]})
        self.assertEqual({row["dvp_id"]: row["samples"] for row in report["tests"]}, {"T1": 3, "T2": None, "P1": None, "P2": 5})
        self.assertIn("T2, P1", report["findings"][-1])


class ReportTests(unittest.TestCase):
    def test_a_missing_result_is_said_to_be_unchecked(self):
        project = load_project("equipment_bracket")
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(set(run_checks(Path(folder), project)), {"M6"})
            saved, text = write_run_basis(Path(folder), project)
            self.assertEqual(json.loads(saved.read_text(encoding="utf-8"))["project"], "equipment_bracket")
            self.assertIn("Not checked", text.read_text(encoding="utf-8"))

    def test_the_text_lists_every_item(self):
        report = basis_report(load_project("seat_riser"))
        text = format_basis(report)
        self.assertEqual(sum(line.startswith("| ") for line in text.splitlines()), len(report["items"]) + 5 + 6)


class PageTests(unittest.TestCase):
    def setUp(self):
        from workbench import server
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.runs = Path(folder.name)
        runs = patch.object(server, "RUNS", self.runs)
        runs.start()
        self.addCleanup(runs.stop)
        self.server = server.WorkbenchServer(("127.0.0.1", 0), server.Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def get(self, path):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.server.server_port}{path}", timeout=20) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    def test_projects_and_saved_runs_are_served(self):
        (self.runs / "one").mkdir()
        write_run_basis(self.runs / "one", load_project())
        self.assertIn("/static/basis.js", self.get("/basis")[1])
        routes = [item["route"] for item in json.loads(self.get("/api/basis")[1])]
        self.assertEqual((routes[0], routes[-1]), (f"project/{load_project().id}", "run/one"))
        for route in routes:
            status, body = self.get(f"/api/basis/{route}")
            self.assertEqual((status, bool(json.loads(body)["items"])), (200, True))
        for route in ("project/none", "run/none", "other/one"):
            self.assertEqual(self.get(f"/api/basis/{route}")[0], 404, route)


if __name__ == "__main__":
    unittest.main()
