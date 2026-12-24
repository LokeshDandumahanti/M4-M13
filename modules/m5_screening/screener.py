"""M5: Concept screening (coarse FEA / proxy, DFM, weighted decision matrix)."""

from __future__ import annotations

import math
from pathlib import Path

from core.project import Project, load_project
from modules.m4_concepts.dfm_check import DfmCheckResult
from modules.m5_screening.coarse_fea import run_coarse_c3d10_fea
from modules.m5_screening.scoring import criterion_points, weighted_score
from schemas.pipeline import (
    ConceptArtifact,
    ConceptScore,
    ScreeningCheck,
    ScreeningMeshSensitivity,
    ScreeningResult,
)


def screen_concepts(
    concepts_with_dfm: list[tuple[ConceptArtifact, DfmCheckResult]],
    out_dir: Path,
    project: Project | None = None,
) -> ScreeningResult:
    """Evaluate concepts across DFM, mass, and coarse structural metrics."""
    out_dir.mkdir(parents=True, exist_ok=True)
    project = project or load_project()
    setup, scoring = project.spec.screening, project.screening_model
    if not math.isclose(sum(float(value) for value in scoring["weights"].values()), 1.0, abs_tol=1e-6):
        raise ValueError("M5 decision weights must sum to 1.0")
    if not math.isclose(sum(float(value) for value in scoring["structural_subweights"].values()), 1.0, abs_tol=1e-6):
        raise ValueError("M5 structural subweights must sum to 1.0")
    groups = {"stress": "stress", "stiffness_z": "stiffness", "stiffness_x": "stiffness", "first_mode": "modal"}
    if unscored := {name for name, share in scoring["structural_subweights"].items() if share} - {
            groups[check.metric] for check in setup.checks}:
        raise ValueError(f"M5 gives a score to {', '.join(sorted(unscored))} without a limit to score against.")
    max_mass_g = project.mass_limit_g
    limits = {check.metric: float(project.lookup(check.limit)) for check in setup.checks}

    sensitivity_config = scoring.get("mesh_sensitivity")
    if sensitivity_config:
        near_limit = float(sensitivity_config["near_limit_fraction"])
        comparison_size = float(sensitivity_config["comparison_mesh_size_mm"])
        if not (0 < near_limit < 1 and 0 < comparison_size < 4.0):
            raise ValueError("M5 mesh sensitivity needs a positive near-limit fraction below one and a finer mesh than 4 mm.")

    def limit_check(name: str, value: float | None, operator: str, limit: float, unit: str) -> ScreeningCheck:
        if value is None or not math.isfinite(value) or value < 0:
            return ScreeningCheck(name=name, status="NOT_EVALUATED", operator=operator, limit=limit, unit=unit)
        margin = value - limit if operator == ">=" else limit - value
        status = "PASS" if (margin > 0 if operator == "<" else margin >= 0) else "FAIL"
        return ScreeningCheck(name=name, status=status, value=value, operator=operator, limit=limit, unit=unit, margin=margin)

    def structural_checks(values: dict) -> list[ScreeningCheck]:
        return [limit_check(check.name, values[check.metric], check.operator, limits[check.metric], check.unit)
                for check in setup.checks]

    def analyse(artifact: ConceptArtifact, **options) -> tuple[dict, str]:
        """Run the coarse model. A value that is not a usable number counts as not evaluated."""
        stress, mode, stiffness_z, stiffness_x, method = run_coarse_c3d10_fea(artifact, project, **options)
        values = {"stress": stress, "first_mode": mode, "stiffness_z": stiffness_z, "stiffness_x": stiffness_x}
        return {name: value if value is not None and math.isfinite(value) and value >= 0 else None
                for name, value in values.items()}, method

    scores: list[ConceptScore] = []
    for artifact, dfm in concepts_with_dfm:
        cid = artifact.parameters.concept_id
        dfm_status = "PASS" if dfm.passed else "FAIL" if dfm.violations else "NOT_EVALUATED"
        checks = [
            ScreeningCheck(name="DFM", status=dfm_status),
            limit_check("CAD mass", artifact.mass_g, "<=", max_mass_g, "g"),
        ]
        notes = list(dfm.violations) + [f"DFM not checked: {item}" for item in dfm.unevaluated_checks]
        values = dict.fromkeys(groups)
        solver_mode = "skipped_preliminary_gate"
        if all(check.status == "PASS" for check in checks):
            values, solver_mode = analyse(artifact)
        else:
            notes.append("Structural screening skipped because a preliminary gate did not clear.")
        structural = structural_checks(values)
        checks.extend(structural)
        sensitivity = None
        if sensitivity_config and all(check.margin is not None for check in structural):
            near_checks = {
                check.name for check in structural if abs(check.margin) <= near_limit * abs(check.limit)
            }
            if near_checks and all(check.status == "PASS" or check.name in near_checks for check in structural):
                try:
                    finer_values, method = analyse(artifact, mesh_size_mm=comparison_size)
                except RuntimeError as error:
                    notes.append(f"Comparison mesh analysis could not be completed: {error}")
                    sensitivity = ScreeningMeshSensitivity(comparison_mesh_size_mm=comparison_size, status="NOT_EVALUATED")
                else:
                    comparison = structural_checks(finer_values)
                    changed = [nominal.name for nominal, finer in zip(structural, comparison)
                               if finer.status in {"PASS", "FAIL"} and nominal.status != finer.status]
                    complete = all(check.status != "NOT_EVALUATED" for check in comparison)
                    sensitivity = ScreeningMeshSensitivity(
                        comparison_mesh_size_mm=comparison_size,
                        status="OUTCOME_CHANGED" if changed else "UNCHANGED" if complete else "NOT_EVALUATED",
                        analysis_method=method, checks=comparison, changed_checks=changed,
                    )
                    if changed:
                        notes.append("Mesh sensitivity changed the screening outcome for " + ", ".join(changed) + ".")
        statuses = {check.status for check in checks}
        gate_status = "FLAGGED" if "FAIL" in statuses else "NOT_EVALUATED" if "NOT_EVALUATED" in statuses else "ELIGIBLE"
        weighted = None
        if all(values[metric] is not None for metric in limits):
            weighted = weighted_score(scoring, criterion_points(scoring, limits, max_mass_g, artifact.mass_g, values))
        scores.append(ConceptScore(
            concept_id=cid, mass_g=artifact.mass_g, dfm_pass=dfm.passed, dfm_violations=dfm.violations,
            coarse_max_von_mises_MPa=values["stress"], coarse_first_mode_Hz=values["first_mode"],
            coarse_vertical_stiffness_kN_mm=values["stiffness_z"],
            coarse_fore_aft_stiffness_kN_mm=values["stiffness_x"],
            coarse_analysis_method=solver_mode, coarse_stress_statistic="99.5th percentile von Mises",
            weighted_score=weighted, gate_status=gate_status, gate_checks=checks, gate_notes=notes,
            mesh_sensitivity=sensitivity,
            ai_rationale="; ".join(f"{check.name}: {check.status.replace('_', ' ').lower()}" for check in checks),
        ))

    tier = {"ELIGIBLE": 0, "FLAGGED": 1, "NOT_EVALUATED": 2}
    ranked = sorted(scores, key=lambda score: (
        tier[score.gate_status], -(score.weighted_score if score.weighted_score is not None else -1), score.concept_id
    ))
    recommended = next((score for score in ranked if score.gate_status == "ELIGIBLE"), None)
    recommendation = recommended.concept_id if recommended else None
    review_note = ""
    if recommended and recommended.mesh_sensitivity and recommended.mesh_sensitivity.status != "UNCHANGED":
        review_note = " Review the comparison mesh before relying on this screening recommendation."
    result = ScreeningResult(
        scores=ranked,
        recommended_concept_id=recommendation,
        selected_concept_id=recommendation,
        selection_rationale=(
            f"Recommended {recommendation} because it cleared the configured screening gates "
            "and had the highest weighted score among eligible concepts." + review_note
            if recommendation else "No concept cleared every screening gate. Revise the designs or record an engineer override."
        ),
        methodology_notes=[
            f"Screening weights are loaded from {Path(project.spec.requirements)}.",
            "Mandatory screening checks determine eligibility before weighted ranking. A missing analysis has no score.",
            setup.method_note,
            "The comparison mesh reports sensitivity of near-limit structural checks. Baseline results determine the ranking.",
        ],
    )
    (out_dir / "screening_result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
    return result

