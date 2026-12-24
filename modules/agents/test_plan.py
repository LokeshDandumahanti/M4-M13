"""Link each drafted failure mode to a planned test, or draft a new one. It never adds a simulation deck."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

from pydantic import ValidationError

from core.project import Project
from modules.agents.checks import Finding
from modules.agents.draft import DfmeaLine, TestLine
from modules.agents.model_client import ask_json
from modules.agents.runner import (
    Ask, DraftFile, Request, Role, Session, Shown, Taken, object_schema, of_kind, read_statement, rows, shown_sources, statement_schema, unreadable,
)
from modules.agents.sources import SourceBook

NEW_TEST = ("setup", "measurement", "limit", "samples")


def test_schema(asked: list[str], shown: Shown) -> dict:
    statement = statement_schema(shown)
    optional = {"anyOf": [statement, {"type": "null"}]}
    new = object_schema({"name": {"type": "string"}, "method": {"enum": ["physical_test", "analysis", "inspection"]},
                   "setup": statement, "measurement": statement, "limit": optional, "samples": optional})
    return object_schema({"lines": {"type": "array", "maxItems": len(asked), "items": object_schema({
        "failure_line_id": {"enum": asked}, "existing_test_id": {"enum": [*of_kind(shown, "test"), None]},
        "purpose": statement, "new_test": {"anyOf": [new, {"type": "null"}]}})}})


def read_test_line(raw: dict, mode: DfmeaLine, shown: Shown) -> TestLine:
    new = raw["new_test"] or {}
    if unknown := set(raw) - {"failure_line_id", "existing_test_id", "purpose", "new_test"} | set(new) - {"name", "method", *NEW_TEST}:
        raise KeyError(f"unknown field {sorted(unknown)[0]}")
    return TestLine(
        line_id="AI-DVP-00", failure_line_id=mode.line_id, requirement_ids=mode.requirement_ids,
        existing_test_id=raw["existing_test_id"], purpose=read_statement(raw["purpose"], shown),
        name=new.get("name", ""), method=new.get("method"),
        **{name: read_statement(new[name], shown) if new.get(name) else None for name in NEW_TEST})


def draft_tests(role: Role, book: SourceBook, out_dir: Path, project: Project, dfmea_path: Path, *, ask: Ask = ask_json,
                seed: int = 1, progress: Callable[[str], None] = lambda text: None) -> DraftFile:
    """Draft one line for each usable failure mode of a DFMEA draft."""
    content = dfmea_path.read_bytes()
    dfmea = DraftFile.model_validate_json(content)
    if dfmea.role != "dfmea" or dfmea.project != project.spec.id:
        raise ValueError(f"{dfmea_path} is not a DFMEA draft of {project.spec.id}.")
    changed = [key for key, digest in dfmea.source_sha256.items()
               if (source := book.get(*key.split(":", 1))) is None or source.sha256 != digest]
    if changed:
        raise ValueError(f"{changed[0]} changed since the failure modes were drafted. Draft them again.")
    modes = {item.line.line_id: item.line for item in dfmea.lines if item.label != "Needs fixing"}
    session = Session(role, book, out_dir, project, ask, seed)

    def request(open_ids: list[str]) -> Request:
        requirements = list(dict.fromkeys(req_id for line_id in open_ids for req_id in modes[line_id].requirement_ids))
        shown = shown_sources(book, requirements)
        asked = [{"failure_line_id": line_id, "requirement_ids": list(modes[line_id].requirement_ids),
                  "failure_mode": modes[line_id].failure_mode.text, "cause": modes[line_id].failure_cause.text}
                 for line_id in open_ids]
        return Request(asked, shown, test_schema(open_ids, shown))

    def take(data: dict, open_ids: list[str], shown: Shown, attempt: int) -> Taken:
        done, notes, results = set(), [], []
        for raw in rows(data, "lines"):
            try:
                line_id = raw["failure_line_id"]
                if line_id not in open_ids or line_id in done:
                    notes.append(f"{line_id}: give one line for each asked failure mode.")
                    continue
                line = read_test_line(raw, modes[line_id], shown)
            except (ValidationError, KeyError, TypeError, AttributeError) as error:
                notes.append(f"A line could not be read ({unreadable(error)}).")
                continue
            item = session.judge(line, attempt)
            results.append({"failure_line_id": line_id, "label": item.label, "findings": item.findings})
            if item.label == "Needs fixing":
                notes += [f"{line_id} {f.where}: {f.message}" for f in item.findings if f.level == "error"]
                session.refused[line_id] = item
            else:
                session.kept.append(item)
                done.add(line_id)
        return Taken(done, notes, results)

    def open_modes(lines: list[TestLine]) -> list[Finding]:
        usable = {item.line.failure_line_id for item in session.kept if item.label != "Needs fixing"}
        return [Finding("coverage", line_id, "No test catches this failure mode yet.") for line_id in modes if line_id not in usable]

    ids = list(modes)
    session.all_groups([ids[i:i + role.batch_size] for i in range(0, len(ids), role.batch_size)], request, take, progress)
    return session.save("AI-DVP", ids, open_modes, based_on={"dfmea": hashlib.sha256(content).hexdigest()})
