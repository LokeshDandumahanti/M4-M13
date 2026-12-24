"""Take the lines an engineer approved out of a draft, and turn them into the rows a run uses.

An approved file proves itself each time a run loads it: every line is checked again against today's sources, and its
decision must still match. One line that no longer holds stops the run.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from core.content import FailureMode
from core.family import Strict
from core.features import Feature
from modules.agents.draft import DfmeaLine, TestLine
from modules.agents.review import book_of_part, judge, read_drafts, read_part, reviewed_lines
from modules.agents.sources import SourceBook

SCOPES = {"physical_test": "PHYSICAL_TEST", "analysis": "ANALYSIS", "inspection": "INSPECTION"}


class ApprovedLine(Strict):
    role: str
    line: DfmeaLine | TestLine
    edited: bool
    decision: dict
    sources: dict[str, str]        # the exact text each statement was approved with, by kind and ID


class ApprovedFile(Strict):
    kind: str = "vaiper.approved_lines"
    version: int = 1
    project: str
    draft: str
    models: dict[str, dict]
    part: dict
    lines: tuple[ApprovedLine, ...]

    @property
    def modes(self) -> list[ApprovedLine]:
        return [item for item in self.lines if isinstance(item.line, DfmeaLine)]

    @property
    def tests(self) -> dict[str, TestLine]:
        """The approved test of each failure mode."""
        return {item.line.failure_line_id: item.line for item in self.lines if isinstance(item.line, TestLine)}


def _test_of(line: DfmeaLine, tests: dict[str, TestLine]) -> str:
    test = tests.get(line.line_id)
    test_id = (test.existing_test_id or test.line_id) if test else line.test_id
    if not test_id:
        raise ValueError(f"{line.line_id} has no approved test that catches it. Approve one, or edit the line.")
    return test_id


def export_approved(folder: Path, project) -> ApprovedFile:
    """Collect the approved lines. Open and rejected lines stay out. A lapsed one stops the export, so it is not lost silently."""
    lines = reviewed_lines(folder, project)
    if lapsed := [key for key, item in lines.items() if item.state == "lapsed"]:
        raise ValueError(f"{', '.join(lapsed)}: the approval lapsed. Approve or reject again.")
    approved = {key: item for key, item in lines.items() if item.state == "approved"}
    if not any(isinstance(item.line, DfmeaLine) for item in approved.values()):
        raise ValueError("No failure mode is approved yet.")
    if alone := [key for key, item in approved.items() if isinstance(item.line, TestLine) and item.line.failure_line_id not in approved]:
        raise ValueError(f"{alone[0]} is approved, but its failure mode {approved[alone[0]].line.failure_line_id} is not.")
    book = book_of_part(read_part(folder), project)
    drafts = read_drafts(folder)
    result = ApprovedFile(
        project=project.id, draft=folder.name, part=read_part(folder),
        models={role: draft.model_dump(mode="json", include={"model", "model_sha256", "role_version", "prompt_sha256"})
                for role, draft in drafts.items()},
        lines=tuple(ApprovedLine(role=item.role, line=item.line, edited=item.edited, decision=item.history[-1],
                                 sources={f"{kind}:{key}": book.get(kind, key).text for kind, key in item.cited})
                    for item in approved.values()))
    for item in result.modes:
        _test_of(item.line, result.tests)
    return result


def read_approved(content: bytes, project) -> ApprovedFile:
    try:
        file = ApprovedFile.model_validate_json(content)
    except ValidationError as error:
        first = error.errors()[0]
        raise ValueError(f"The approved file cannot be read: {'.'.join(map(str, first['loc']))}: {first['msg']}") from error
    if file.kind != "vaiper.approved_lines" or file.version != 1 or file.project != project.id:
        raise ValueError(f"This is not an approved file of {project.id}.")
    return file


def confirm(file: ApprovedFile, book: SourceBook) -> None:
    """Stop at the first line whose approval does not hold against these sources."""
    judged = {}
    ids = [item.line.line_id for item in file.lines]
    if len(set(ids)) != len(ids):
        raise ValueError("The approved file lists a line twice.")
    for item in sorted(file.lines, key=lambda entry: isinstance(entry.line, TestLine)):
        line_id = item.line.line_id
        if item.decision.get("action") != "approve" or not str(item.decision.get("engineer", "")).strip():
            raise ValueError(f"{line_id} is not approved.")
        judged[line_id] = now = judge(item.role, item.line, [item.decision], item.edited, judged, book)
        if now.state != "approved":
            raise ValueError(f"{line_id}: the approval no longer holds, because the line or its sources changed. Review it again.")


def confirm_for_part(project, features: list[Feature], concept) -> list[str]:
    """Check the lines this part uses against the part itself. Returns the IDs of the rows they become."""
    file, book = project.approved, SourceBook.from_project(project, features, concept)
    used = {item.line.line_id for item in file.modes if item.line.feature is None or item.line.feature in book.features}
    lines = tuple(item for item in file.lines if getattr(item.line, "failure_line_id", item.line.line_id) in used)
    confirm(file.model_copy(update={"lines": lines}), book)
    return [item.line.line_id for item in lines if isinstance(item.line, DfmeaLine) or not item.line.existing_test_id]


def failure_modes(file: ApprovedFile) -> tuple[FailureMode, ...]:
    """The approved failure modes as project entries. Ratings stay empty: only a person fills them in."""
    modes = []
    for item in file.modes:
        line = item.line
        modes.append(FailureMode(
            item_id=line.line_id, needs=line.feature, function_and_req_ids=line.requirement_ids,
            failure_mode=line.failure_mode.text, failure_effect=line.failure_effect.text, failure_cause=line.failure_cause.text,
            prevention_control=line.prevention.text, detection_control=line.detection.text, linked_dvp_id=_test_of(line, file.tests)))
    return tuple(modes)


def planned_tests(file: ApprovedFile) -> tuple[tuple[str | None, dict], ...]:
    """The approved new tests as planned work, each with the feature it needs. A missing limit or sample count is stated."""
    features = {item.line.line_id: item.line.feature for item in file.modes}
    tests = []
    for line in file.tests.values():
        if line.existing_test_id:
            continue
        steps = [f"{name}: {claim.text.rstrip('.')}." for name, claim in (("Set-up", line.setup), ("Measure", line.measurement)) if claim]
        limit = f"{line.limit.text.rstrip('.')}." if line.limit else "Limit not agreed."
        tests.append((features[line.failure_line_id], {
            "dvp_id": line.line_id, "name": line.name, "scope": SCOPES[line.method], "req_ids": list(line.requirement_ids),
            "acceptance_criterion": " ".join([*steps, limit]),
            "sample_plan": line.samples.text if line.samples else "Sample count not agreed"}))
    return tuple(tests)


def write_approved(folder: Path, project, target: Path) -> ApprovedFile:
    file = export_approved(folder, project)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(file.model_dump(mode="json"), indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return file
