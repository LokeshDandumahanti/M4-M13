"""M6: AIAG-VDA 7-step DFMEA generator from the project's failure modes and the selected concept."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Literal

from core.content import applies
from core.project import Project, load_project
from modules.m6_dfmea.priority_table import published_priority
from schemas.pipeline import ConceptArtifact, DfmeaRow


def calculate_action_priority(
    severity: int | None,
    occurrence: int | None,
    detection: int | None,
) -> Literal["H", "M", "L", "PENDING_REVIEW"]:
    """The priority from the published table, or PENDING_REVIEW until all three ratings are there."""
    if severity is None or occurrence is None or detection is None:
        return "PENDING_REVIEW"
    return published_priority(severity, occurrence, detection)


def generate_dfmea(
    concept: ConceptArtifact,
    out_dir: Path | None = None,
    project: Project | None = None,
    feature_kinds: set[str] | None = None,
) -> list[DfmeaRow]:
    """Fill the project's failure modes in for one concept. Occurrence and detection stay open for the engineer.

    ``feature_kinds`` leaves out the modes of features that the concept does not have.
    """
    project = project or load_project()
    listed = project.failure_modes.modes
    for kind, plural, single in (("weld", "welds", "a weld"), ("pressed", "pressed shapes", "a pressed shape")):
        if kind in (feature_kinds or ()) and not any(mode.needs == kind for mode in listed):
            raise ValueError(f"{concept.parameters.concept_id} has {plural}, but the project lists no failure mode for {single}. "
                             f"Add the modes with 'needs: {kind}' in the family pack to failure_modes.yaml.")
    cid = concept.parameters.concept_id
    values = concept.parameters.model_dump()

    def text(value: str) -> str:
        return project.fill(value, concept=values)

    rows = [
        DfmeaRow(
            item_id=mode.item_id,
            function_and_req_ids=list(mode.function_and_req_ids),
            failure_mode=text(mode.failure_mode),
            failure_effect=text(mode.failure_effect),
            severity=mode.severity,
            failure_cause=text(mode.failure_cause),
            prevention_control=text(mode.prevention_control),
            detection_control=text(mode.detection_control),
            special_characteristic=mode.special_characteristic,
            linked_dvp_id=mode.linked_dvp_id,
        )
        for mode in listed if applies(mode, feature_kinds)
    ]

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{cid}_dfmea.json").write_text(
            json.dumps([r.model_dump() for r in rows], indent=2), encoding="utf-8"
        )
        (out_dir / f"{cid}_dfmea_method.json").write_text(
            json.dumps({
                "status": "DRAFT_FOR_CROSS_FUNCTIONAL_REVIEW",
                "rating_policy": "Severity, occurrence, and detection ratings are not finalized by this generator.",
                "action_priority_policy": (
                    "Suggested priorities follow the AIAG and VDA Action Priority table as printed in two published "
                    "copies. Check them against the organization's licensed handbook before production use."
                ),
            }, indent=2),
            encoding="utf-8",
        )
        csv_path = out_dir / f"{cid}_dfmea.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(DfmeaRow.model_fields.keys()))
            writer.writeheader()
            for r in rows:
                d = r.model_dump()
                d["function_and_req_ids"] = "; ".join(d["function_and_req_ids"])
                writer.writerow(d)

    return rows

