"""Where every requirement stands after a DFMEA draft: an existing mode, a drafted one, a reason, or still open."""

from __future__ import annotations

from core.content import applies
from core.project import Project
from modules.agents.runner import DraftFile
from modules.agents.sources import SourceBook


def existing_modes(project: Project, book: SourceBook) -> dict[str, list[str]]:
    """The project's own failure modes of each requirement, for the features this part has."""
    found: dict[str, list[str]] = {}
    for mode in project.failure_modes.modes:
        if applies(mode, set(book.features)):
            for req_id in mode.function_and_req_ids:
                found.setdefault(req_id, []).append(mode.item_id)
    return found


def gaps(project: Project, book: SourceBook) -> list[str]:
    """Requirements that no existing failure mode uses. These are all the agent is asked about."""
    covered = existing_modes(project, book)
    return [req_id for req_id in book.requirement_ids if req_id not in covered and req_id not in book.absent]


def coverage(project: Project, book: SourceBook, draft: DraftFile) -> dict[str, dict]:
    """One entry for each requirement of the document. ``open`` is never shown as covered."""
    existing = existing_modes(project, book)
    lines = {req_id: item for item in draft.lines for req_id in item.line.requirement_ids}
    reasons = {item.requirement_id: item for item in draft.no_failure_mode}
    result = {}
    for req_id in book.requirement_ids:
        if req_id in book.absent:
            result[req_id] = {"state": "absent", "note": "It is in the document, but not in the pipeline's requirements file."}
        elif req_id in existing:
            result[req_id] = {"state": "existing", "failure_modes": existing[req_id]}
        elif req_id in lines and lines[req_id].label != "Needs fixing":
            result[req_id] = {"state": "drafted", "failure_modes": [lines[req_id].line.line_id], "label": lines[req_id].label}
        elif req_id in reasons:
            result[req_id] = {"state": "no_failure_mode", "note": reasons[req_id].reason}
        else:
            result[req_id] = {"state": "open", "note": "A drafted line needs fixing." if req_id in lines else "The agent gave no usable answer."}
    return result


def supplier_questions(draft: DraftFile) -> list[dict]:
    """Causes that come from making the part. They belong in the supplier's process FMEA, so they become questions."""
    return [{"line_id": item.line.line_id, "requirement_ids": list(item.line.requirement_ids),
             "question": f"How does your process prevent and detect this cause? {item.line.failure_cause.text}"}
            for item in draft.lines if item.line.cause_kind == "process"]
