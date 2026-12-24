"""M9: read M8 solver evidence and report criterion-level status for every CAE case.

Four statuses stay separate:

* ``solver_status``: did CalculiX run to completion?
* ``model_currency``: does the result still describe the saved plan and deck inputs?
* ``acceptance_outcome``: do the captured values meet the configured checks?
* ``engineering_validity``: is the model fit for sign-off (copied from the solver record)?

A missing result is never a pass. Screening cases are reported, but flagged.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from core.probes import loaded_set, probes_of, read_probe
from modules.m7_dvp.evidence import apply_working_load_acceptance, case_model_inputs, read_plan
from modules.m8_cae_prep.ccx_runner import (
    LOADED_REF, UNLOAD_REF, _parse_ccx_text, _reference_displacements, evaluate_acceptance,
)
from modules.m8_cae_prep.deck_manifest import MANIFEST_NAME, is_screening_case, read_deck_manifest
from modules.m8_cae_prep.working_load import reviewed_assembly
from schemas.pipeline import AcceptanceCheck, M9CaseReport, M9CriterionResult, M9Report
from schemas.versions import VERIFICATION_EVIDENCE, check_schema

REPORT_PATH = Path("m9_results") / "m9_report.json"


def results_from_dat(text: str, *, has_unload: bool, loaded_ref: str = LOADED_REF) -> dict[str, float | tuple | list | None]:
    """Extract numeric results from CalculiX .dat text for a generated (non-assembly) deck."""
    steps = [line for line in text.splitlines() if line.replace(" ", "").upper().startswith("STEP2")]
    split = text.find(steps[0]) if has_unload and steps else -1
    loaded = text[:split] if split >= 0 else text
    freqs, displacement, max_vm, peeq = _parse_ccx_text(loaded, loaded_ref)
    residual = None
    if split >= 0:
        for vector in _reference_displacements(text[split:], UNLOAD_REF):
            residual = sum(value * value for value in vector) ** 0.5
    return {"frequencies_hz": freqs, "displacement_mm": displacement, "max_von_mises_MPa": max_vm,
            "max_plastic_strain": peeq, "residual_displacement_mm": residual}


def assess_dat(dat_path: Path, activity: dict) -> M9CaseReport:
    """Assess one raw .dat file against a DVP case without a saved evidence record."""
    checks = [AcceptanceCheck.model_validate(check) for check in activity.get("acceptance_checks", [])]
    if not dat_path.is_file():
        return _case(activity, solver_status="NOT_RUN", currency="NO_EVIDENCE", solver={},
                     notes=["No solver output file was found."])
    probes = probes_of(activity)
    values = results_from_dat(dat_path.read_text(encoding="utf-8", errors="ignore"),
                              has_unload=bool(activity.get("unload_after_load")),
                              loaded_ref=loaded_set(probes) or LOADED_REF)
    status, results = evaluate_acceptance(
        checks, completed=True, frequencies_hz=values["frequencies_hz"],
        displacement_mm=values["displacement_mm"], max_von_mises_MPa=values["max_von_mises_MPa"],
        force_vector_N=tuple(activity.get("force_vector_N") or (0.0, 0.0, 0.0)),
        residual_displacement_mm=values["residual_displacement_mm"],
        max_plastic_strain=values["max_plastic_strain"], probes=probes,
    )
    displacement = values["displacement_mm"]
    solver = {
        "completed": True, "acceptance_results": results,
        "eigenvalues_hz": values["frequencies_hz"],
        "max_displacement_mm": sum(v * v for v in displacement) ** 0.5 if displacement else None,
        "displacement_vector_mm": displacement,
        "residual_displacement_mm": values["residual_displacement_mm"],
        "max_von_mises_MPa": values["max_von_mises_MPa"],
        "max_plastic_strain": values["max_plastic_strain"],
        # A bare .dat file carries no material provenance.
        "elastic_only": True, "engineering_validity": "NOT_ASSESSED",
    }
    return _case(activity, solver_status="COMPLETED", currency="NO_EVIDENCE", solver=solver,
                 notes=["Assessed from a raw .dat file without a saved evidence record."])


def _no_response(activity: dict, solver: dict) -> bool:
    """A loaded static case whose displacement and stress are all zero did not really solve."""
    if activity.get("analysis_type") == "modal":
        return False
    load = [abs(float(v)) for v in (activity.get("force_vector_N") or []) + (activity.get("moment_vector_Nm") or [])]
    if not any(load):
        return False
    moved = [abs(float(v)) for v in (solver.get("displacement_vector_mm") or [])]
    if solver.get("max_displacement_mm") is not None:
        moved.append(abs(float(solver["max_displacement_mm"])))
    stress = solver.get("max_von_mises_MPa")
    return bool(moved) and not any(moved) and (stress is None or float(stress) == 0.0)


def _case(activity: dict, *, solver_status: str, currency: str, solver: dict,
          evidence_id: str | None = None, notes: list[str] | None = None) -> M9CaseReport:
    notes = list(notes or [])
    checks = activity.get("acceptance_checks", [])
    screening = is_screening_case(activity)
    record = {"activity_id": activity["dvp_id"], "solver_result": copy.deepcopy(solver)}
    if activity.get("unload_after_load") and solver.get("completed"):
        apply_working_load_acceptance(record, activity)
    captured = {item["metric"]: item for item in record["solver_result"].get("acceptance_results", [])}
    completed = solver_status == "COMPLETED"
    empty = completed and _no_response(activity, solver)
    if empty:
        notes.append("The solver finished but reported no displacement or stress under a non-zero load, so the result is "
                     "not used. This happens when the equation solver runs out of memory. Solve the case again.")
    criteria = []
    for check in checks:
        result = captured.get(check["metric"])
        if empty:
            status, value, reason = "NOT_EVALUATED", None, "The solver reported no response to the applied load."
        elif not completed:
            status, value, reason = "NOT_EVALUATED", None, "The solver did not produce a completed result."
        elif result is None:
            status, value, reason = "NOT_AVAILABLE", None, "The solver output did not contain this value."
        else:
            status, value, reason = result["status"], result.get("value"), result.get("reason", "")
            if status == "NOT_AVAILABLE" and not reason:
                reason = "The solver output did not contain this value."
        criteria.append(M9CriterionResult(metric=check["metric"], operator=check["operator"], limit=check["limit"],
                                          unit=check["unit"], value=value, status=status, reason=reason))

    if not checks:
        outcome = "NOT_CONFIGURED"
        notes.append("No numeric acceptance checks are configured for this case.")
    elif not completed:
        outcome = "NOT_EVALUATED"
    elif currency in {"STALE_MODEL", "STALE_PLAN"}:
        outcome = "NOT_EVALUATED"
        notes.append("The result predates the current plan or deck inputs. Run the case again.")
    elif any(item.status == "FAIL" for item in criteria):
        outcome = "FAIL"
    elif all(item.status == "PASS" for item in criteria):
        outcome = "PASS"
    else:
        outcome = "INCOMPLETE"
    if screening:
        notes.append("Screening evidence only. Use the linked installed-system or physical activity for sign-off.")

    # Every number is read by its probe name. The value a check was judged on wins over the rounded summary.
    numeric, units = {}, {}
    for probe in probes_of(activity):
        if probe.name in captured:
            value = captured[probe.name].get("value")
        elif probe.kind == "displacement" and probe.direction == "magnitude":
            value = solver.get("max_displacement_mm")
        else:
            value = read_probe(
                probe, frequencies_hz=solver.get("eigenvalues_hz") or [],
                displacement_mm=solver.get("displacement_vector_mm"), force_vector_N=activity.get("force_vector_N"),
                residual_displacement_mm=solver.get("residual_displacement_mm"),
                max_von_mises_MPa=solver.get("max_von_mises_MPa"), max_plastic_strain=solver.get("max_plastic_strain"))
        if value is not None:
            numeric[probe.name], units[probe.name] = value, probe.unit
    return M9CaseReport(
        dvp_id=activity["dvp_id"], load_case_id=activity["load_case_id"], analysis_type=activity["analysis_type"],
        req_ids=list(activity["req_ids"]), screening_only=screening, evidence_id=evidence_id,
        solver_status=solver_status, model_currency=currency, numeric_results=numeric,
        numeric_units=units, criteria=criteria, acceptance_outcome=outcome,
        engineering_validity=solver.get("engineering_validity", "NOT_ASSESSED"), notes=notes,
    )


def _load_records(run: Path) -> list[dict]:
    records = []
    for path in sorted((run / "verification_evidence").glob("*.json")):
        if path.is_symlink():
            continue
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("run_id") != run.name or record.get("source") != "CALCULIX":
            continue
        check_schema(record, VERIFICATION_EVIDENCE)
        records.append(record)
    return records


def _solver_status(record: dict) -> str:
    solver = record.get("solver_result") or {}
    if solver.get("completed"):
        return "COMPLETED"
    if record.get("outcome") == "CANCELLED" or solver.get("execution_status") == "CANCELLED":
        return "CANCELLED"
    if solver.get("execution_status") == "TIMED_OUT":
        return "TIMED_OUT"
    return "BLOCKED" if record.get("outcome") == "BLOCKED" else "FAILED"


def assess_run(run: Path, *, write: bool = True) -> M9Report:
    """Build the M9 report for a run from its DVP, deck manifest and solver evidence."""
    plan, digest = read_plan(run)
    if not plan:
        raise ValueError(f"{run} has no M7 verification plan.")
    mesh_report = run / "m8_cae" / "mesh_report.json"
    concept = json.loads(mesh_report.read_text(encoding="utf-8")).get("concept_id") if mesh_report.is_file() else None
    manifest = read_deck_manifest(run)
    manifest_path = run / "m8_cae" / MANIFEST_NAME
    assembly = None
    hashes: dict[str, str | None] = {}
    by_activity: dict[str, list[dict]] = {}
    for record in _load_records(run):
        by_activity.setdefault(record["activity_id"], []).append(record)

    cases = []
    for activity in plan.get("cae_load_cases", []):
        records = sorted(by_activity.get(activity["dvp_id"], []), key=lambda item: (item["recorded_at"], item["id"]))
        completed = [item for item in records if (item.get("solver_result") or {}).get("completed")]
        # A later blocked or cancelled attempt does not erase a completed result.
        record = (completed or records or [None])[-1]
        if record is None:
            cases.append(_case(activity, solver_status="NOT_RUN", currency="NO_EVIDENCE", solver={},
                               notes=["No solver evidence has been recorded for this case."]))
            continue
        if record["plan_sha256"] != digest:
            currency = "STALE_PLAN"
        else:
            reviewed = bool(record.get("working_load_assembly"))
            if reviewed and assembly is None:
                assembly = reviewed_assembly(run) or {}
            current = case_model_inputs(run, concept, activity["load_case_id"], file_hashes=hashes,
                                        assembly=assembly if reviewed else None) if concept else {}
            saved = {item["file"].replace("\\", "/"): item["sha256"] for item in record.get("inputs", [])}
            stale = not current or None in current.values() or saved != current or (reviewed and not assembly)
            currency = "STALE_MODEL" if stale else "CURRENT"
        notes = []
        if record["outcome"] == "BLOCKED" and not (record.get("solver_result") or {}).get("completed"):
            notes.append(record.get("observed_result", "")[:500])
        cases.append(_case(activity, solver_status=_solver_status(record), currency=currency,
                           solver=record.get("solver_result") or {}, evidence_id=record["id"], notes=notes))

    summary: dict[str, int] = {"cases": len(cases)}
    for case in cases:
        for key in (f"solver_{case.solver_status.lower()}", f"acceptance_{case.acceptance_outcome.lower()}"):
            summary[key] = summary.get(key, 0) + 1
    report = M9Report(
        run_id=run.name, concept_id=concept, created_at=datetime.now(timezone.utc), plan_sha256=digest,
        deck_manifest_sha256=(hashlib.sha256(manifest_path.read_bytes()).hexdigest() if manifest else None),
        summary=summary, cases=cases,
    )
    if write:
        path = run / REPORT_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report


def format_report(report: M9Report) -> str:
    lines = [f"M9 report for {report.run_id} ({report.concept_id})"]
    for case in report.cases:
        checks = "; ".join(
            f"{item.metric} {item.value if item.value is None else round(item.value, 3)} {item.operator} "
            f"{item.limit} {item.unit}: {item.status}" for item in case.criteria) or "no numeric checks"
        flag = " [screening]" if case.screening_only else ""
        lines.append(f"  {case.dvp_id:<15} solver={case.solver_status:<9} model={case.model_currency:<11} "
                     f"acceptance={case.acceptance_outcome:<14}{flag} | {checks}")
    return "\n".join(lines)
