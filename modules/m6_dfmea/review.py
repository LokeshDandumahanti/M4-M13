"""Per-mode engineering review of a saved DFMEA draft."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from core.project import Project, load_project
from modules.m6_dfmea.dfmea_generator import calculate_action_priority


Label = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)]
Rating = Annotated[int, Field(strict=True, ge=1, le=10)]


def propose_review_ratings(item: dict, project: Project | None = None) -> dict | None:
    """Provide the project's provisional starting point for a failure mode. A mode without one stays open."""
    modes = {mode.item_id: mode.starting_ratings for mode in (project or load_project()).failure_modes.modes}
    basis = modes.get(item["item_id"])
    severity = item.get("severity")
    if basis is None or severity is None:
        return None
    return {
        "severity": severity,
        "occurrence": basis.occurrence,
        "detection": basis.detection,
        "action_priority": calculate_action_priority(severity, basis.occurrence, basis.detection),
        "severity_reason": item.get("failure_effect", ""),
        "occurrence_reason": basis.occurrence_reason,
        "detection_reason": basis.detection_reason,
    }


class DfmeaReviewSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    item_id: Label
    revision: int = Field(ge=0, strict=True)
    reviewer: Label = Field(min_length=1)
    review_status: Literal["DRAFT", "ENGINEER_REVIEWED"] = "DRAFT"
    severity: Rating | None = None
    occurrence: Rating | None = None
    detection: Rating | None = None
    action_priority: Literal["H", "M", "L"] | None = None
    priority_reference: Label = ""
    action: str = Field(default="", max_length=1000)
    owner: Label = ""
    due_date: date | None = None
    notes: str = Field(default="", max_length=1600)
    evidence_ids: list[Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]] = Field(
        default_factory=list, max_length=30
    )

    @model_validator(mode="after")
    def validate_review(self):
        complete = None not in (self.severity, self.occurrence, self.detection)
        if self.review_status == "ENGINEER_REVIEWED" and not complete:
            raise ValueError("Enter all three ratings before marking the review as engineer reviewed.")
        if self.action_priority and (not complete or not self.priority_reference):
            raise ValueError("An engineer-entered Action Priority needs all three ratings and a lookup reference.")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("Choose each evidence record once.")
        return self


def linked_evidence(item: dict, evidence: dict) -> list[tuple[dict, list[str]]]:
    """Find current records linked to a requirement referenced by this failure mode."""
    related = set(item["function_and_req_ids"])
    result = []
    for record in evidence["records"].values():
        requirements = sorted(related.intersection(record["requirement_ids"]))
        if requirements and not record["stale"] and record["outcome"] != "CANCELLED":
            result.append((record, requirements))
    return sorted(result, key=lambda pair: pair[0]["recorded_at"], reverse=True)


def make_review(item: dict, history: list[dict], evidence: dict, submission: DfmeaReviewSubmission) -> dict:
    if submission.revision != len(history):
        raise ValueError("This failure mode changed since you opened it. Reopen the review before saving.")
    allowed = {record["id"] for record, _ in linked_evidence(item, evidence)}
    if set(submission.evidence_ids) - allowed:
        raise ValueError("Choose current M7 evidence linked to the failure mode’s requirements.")
    return {
        **submission.model_dump(mode="json"),
        "revision": len(history) + 1,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "suggested_action_priority": calculate_action_priority(
            submission.severity, submission.occurrence, submission.detection
        ),
    }
