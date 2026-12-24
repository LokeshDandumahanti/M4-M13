"""Draft working-load test sheet derived from the run's verification plan."""

from __future__ import annotations

from core.probes import residual_names
from core.project import Project, load_project


def working_load_test_sheet(run_id: str, plan: dict, project: Project | None = None) -> str:
    setup = (project or load_project()).verification.working_load
    if setup is None:
        raise ValueError("This project has no working-load rig test.")
    work = next((item for item in plan.get("cae_load_cases", []) if item.get("unload_after_load")), None)
    rig = next((item for item in plan.get("physical_tests", []) if item["dvp_id"] == setup.rig_test), None)
    if work is None or rig is None:
        raise ValueError("This saved DVP has no working-load rig test.")
    limit = next((item["limit"] for item in work["acceptance_checks"]
                  if item["metric"] in residual_names(work)), None)
    if limit is None or not rig.get("sample_size"):
        raise ValueError("This saved DVP has no residual limit or sample count.")
    force = sum(value * value for value in work["force_vector_N"]) ** 0.5
    samples = "\n".join(f"| {i} | | | | | | |" for i in range(1, rig["sample_size"] + 1))
    return f"""# Draft working-load rig test sheet

Run {run_id} • {plan['document_id']} Rev {plan['source_revision']} • {', '.join(work['req_ids'])} • {rig['dvp_id']}

Use {rig['sample_size']} specimens per the saved DVP. This sheet starts blank and records physical evidence only.

## Setup

- Record the specimen IDs, drawing and fixture revisions, material grade, lot and measured thickness.
- {setup.sheet.fasteners}
- Install each specimen on the representative fixture. Use the approved mounting datums and support geometry.
- Record load-cell and displacement instrument IDs, calibration and measurement resolution. Confirm the method can resolve the {limit:g} mm limit.

## Test

1. After the installed joints seat under clamp load, record the {setup.sheet.datum} in the approved measurement direction.
2. Apply {force:g} N {setup.sheet.load}. Record the force and displacement trace.
3. Remove the external working force while retaining the installed clamp condition. Record the unloaded displacement from the same datum.
4. Calculate residual set from the seated baseline. Compare each specimen with the limit of {limit:g} mm and record any slip, damage or setup deviation.

| Specimen | ID | Seated reading (mm) | Peak force (N) | Unloaded reading (mm) | Residual set (mm) | Pass/fail and notes |
|---|---|---|---|---|---|---|
{samples}

Attach the instrument trace, setup record, photos and any deviation disposition. Record the reviewed result in M7 against {rig['dvp_id']}, criterion `{setup.rig_criterion}`.
"""
