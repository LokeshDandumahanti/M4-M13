"""An engineer's decisions on drafted lines. The draft itself is never edited: every decision is added to review.json.

An approval covers the exact line and the exact text of its sources. If either changes, the approval lapses.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from core.features import Feature
from core.project import Project
from modules.agents.checks import Finding, check_line, label
from modules.agents.coverage import coverage
from modules.agents.draft import DfmeaLine, TestLine, claims
from modules.agents.runner import DraftFile
from modules.agents.sources import SourceBook

DRAFTS = {"dfmea": "dfmea_draft.json", "test_plan": "test_plan_draft.json"}
REVIEW, PART = "review.json", "part.json"
FIXED = {"line_id", "failure_line_id"}
Text = Annotated[str, StringConstraints(strip_whitespace=True)]


class Decision(BaseModel):
    """What the review page sends. ``revision`` is the number of decisions the page had seen for this line."""
    model_config = ConfigDict(extra="forbid")

    line_id: str
    revision: int = Field(ge=0, strict=True)
    action: Literal["approve", "reject", "edit"]
    engineer: Text = Field(min_length=1, max_length=100)
    note: Text = Field(default="", max_length=1000)
    changes: dict = Field(default_factory=dict)


def write_part(folder: Path, run: Path, concept_id: str, features: list[Feature], concept=None) -> None:
    """Keep what the draft knew about the part, so that a review does not depend on the run still being there."""
    data = {"run": run.name, "concept_id": concept_id, "features": [item.model_dump(mode="json") for item in features],
            "concept": concept.model_dump(mode="json") if concept else None}
    (folder / PART).write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


def read_part(folder: Path) -> dict:
    return json.loads((folder / PART).read_text(encoding="utf-8"))


def book_of_part(part: dict, project: Project) -> SourceBook:
    """Today's wording, library and tests, with the part as it was drafted for."""
    concept = project.concept(part["concept"]) if part["concept"] else None
    return SourceBook.from_project(project, [Feature.model_validate(item) for item in part["features"]], concept)


def book_of_draft(folder: Path, project: Project) -> SourceBook:
    return book_of_part(read_part(folder), project)


def read_drafts(folder: Path) -> dict[str, DraftFile]:
    return {role: DraftFile.model_validate_json((folder / name).read_text(encoding="utf-8"))
            for role, name in DRAFTS.items() if (folder / name).is_file()}


def read_history(folder: Path) -> dict[str, list[dict]]:
    path = folder / REVIEW
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class Reviewed(BaseModel):
    """One line as it stands now."""
    role: str
    line: DfmeaLine | TestLine
    state: Literal["open", "approved", "rejected", "lapsed"]
    label: str
    findings: list[Finding]
    edited: bool
    history: list[dict]
    content_sha256: str
    cited: list[tuple[str, str]]


def judge(role: str, line: DfmeaLine | TestLine, history: list[dict], edited: bool, others: dict[str, Reviewed],
          book: SourceBook) -> Reviewed:
    """Check a line against these sources and work out whether its last decision still holds.

    ``others`` holds the failure modes judged before a test line, because a test is approved for one exact failure mode.
    """
    findings = check_line(line, book, by_engineer=edited)
    cited = {(c.source_kind, c.source_id): source.sha256 for c in claims(line).values()
             if (source := book.get(c.source_kind, c.source_id))}
    content = {"line": line.model_dump(mode="json"), "edited": edited,
               "sources": {f"{kind}:{key}": digest for (kind, key), digest in cited.items()}}
    if isinstance(line, TestLine):
        if (mode := others.get(line.failure_line_id)) is None:
            findings.append(Finding("link", "failure_line_id", f"There is no drafted failure mode {line.failure_line_id}."))
        else:
            content["failure_mode"] = mode.content_sha256
    digest, last, state = _digest(content), history[-1] if history else None, "open"
    if last and last["action"] != "edit":
        state = {"approve": "approved", "reject": "rejected"}[last["action"]]
        if last["content_sha256"] != digest or (state == "approved" and label(findings) == "Needs fixing"):
            state = "lapsed"
    return Reviewed(role=role, line=line, state=state, label=label(findings), findings=findings, edited=edited,
                    history=history, content_sha256=digest, cited=list(cited))


def reviewed_lines(folder: Path, project: Project) -> dict[str, Reviewed]:
    """Every line of a draft as it stands today, with its last edit applied."""
    book, history, result = book_of_draft(folder, project), read_history(folder), {}
    for role, draft in read_drafts(folder).items():
        for item in draft.lines:
            line, decisions = item.line, history.get(item.line.line_id, [])
            if edits := [entry for entry in decisions if entry["action"] == "edit"]:
                line = type(line).model_validate(edits[-1]["line"])
            result[line.line_id] = judge(role, line, decisions, bool(edits), result, book)
    return result


def _edited(line: DfmeaLine | TestLine, changes: dict, engineer: str) -> DfmeaLine | TestLine:
    if not changes:
        raise ValueError("Nothing was changed.")
    if unknown := sorted(set(changes) - (set(type(line).model_fields) - FIXED)):
        raise ValueError(f"{unknown[0]} cannot be edited.")
    data = {**line.model_dump(mode="json"), **changes}
    for name, value in changes.items():
        if isinstance(value, dict) and value.get("source_kind") == "engineer":
            data[name] = {**value, "source_id": engineer, "quote": ""}
    try:
        return type(line).model_validate(data)
    except ValidationError as error:
        first = error.errors()[0]
        raise ValueError(f"{'.'.join(str(part) for part in first['loc'])}: {first['msg']}") from error


def decide(folder: Path, project: Project, decision: Decision) -> Reviewed:
    """Record one decision. A line that a check refuses cannot be approved, whoever asks."""
    lines = reviewed_lines(folder, project)
    current = lines.get(decision.line_id)
    if current is None:
        raise ValueError(f"There is no drafted line {decision.line_id}.")
    if decision.revision != len(current.history):
        raise ValueError("This line changed since you opened it. Reload the page before you decide.")
    if decision.action != "edit" and decision.changes:
        raise ValueError("Save the edit first, then decide.")
    if decision.action == "approve":
        if current.label == "Needs fixing":
            errors = "; ".join(f"{item.where}: {item.message}" for item in current.findings if item.level == "error")
            raise ValueError(f"A check refused this line, so it cannot be approved. {errors}")
        if current.label == "Assumption" and not decision.note:
            raise ValueError("This line rests on an assumption. Write why you accept it.")
    if decision.action == "reject" and not decision.note:
        raise ValueError("Write why you reject it.")
    entry = {"action": decision.action, "engineer": decision.engineer, "note": decision.note,
             "at": datetime.now(timezone.utc).isoformat(), "content_sha256": current.content_sha256}
    if decision.action == "edit":
        entry["line"] = _edited(current.line, decision.changes, decision.engineer).model_dump(mode="json")
    history = read_history(folder)
    history.setdefault(decision.line_id, []).append(entry)
    path = folder / REVIEW
    part = path.with_suffix(".tmp")
    part.write_text(json.dumps(history, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    part.replace(path)
    return reviewed_lines(folder, project)[decision.line_id]


ORDER = {"Needs fixing": 0, "Assumption": 1, "Sourced": 2}


def review_view(folder: Path, project: Project) -> dict:
    """What the review page shows: refused lines and assumptions first, each claim beside its source."""
    drafts, book, lines = read_drafts(folder), book_of_draft(folder, project), reviewed_lines(folder, project)

    def show(item: Reviewed) -> dict:
        shown = {name: {**claim.model_dump(), "source_text": source.text if (source := book.get(claim.source_kind, claim.source_id)) else ""}
                 for name, claim in claims(item.line).items()}
        return {**item.model_dump(mode="json", exclude={"findings"}), "claims": shown,
                "findings": [finding._asdict() for finding in item.findings]}

    covered = coverage(project, book, drafts["dfmea"]) if "dfmea" in drafts else {}
    for req_id, item in covered.items():
        if item["state"] == "drafted" and all(lines[line_id].state == "rejected" for line_id in item["failure_modes"]):
            covered[req_id] = {"state": "open", "note": "The drafted line was rejected."}
    return {
        "name": folder.name, "project": project.spec.id, "project_name": project.spec.name, "part": {
            key: value for key, value in read_part(folder).items() if key in ("run", "concept_id")},
        "drafts": {role: {**draft.model_dump(mode="json", include={"status", "problem", "model", "created_at", "role_version"}),
                          "findings": [finding._asdict() for finding in draft.findings]} for role, draft in drafts.items()},
        "lines": [show(item) for item in sorted(lines.values(), key=lambda x: (x.role != "dfmea", ORDER[x.label], x.line.line_id))],
        "no_failure_mode": [item.model_dump(mode="json") for item in drafts["dfmea"].no_failure_mode] if "dfmea" in drafts else [],
        "coverage": covered,
    }
