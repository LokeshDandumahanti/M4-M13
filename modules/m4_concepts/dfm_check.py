"""Forming, envelope and mass checks for one concept. The project states every limit."""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.features import Feature, RuleResult, run_rule
from core.project import Project, load_project
from schemas.pipeline import ConceptParameters


class DfmCheckResult(BaseModel):
    concept_id: str
    passed: bool
    violations: list[str]
    warnings: list[str]
    unevaluated_checks: list[str] = Field(default_factory=list)
    metrics: dict[str, float]


def run_rules(params: ConceptParameters, features: list[Feature] | None, project: Project) -> list[RuleResult]:
    """Apply every forming rule the project uses, in the pack's order."""
    used, nuts = project.spec.dfm.rules, project.spec.dfm.weld_nuts
    features = features and [
        item.model_copy(update={"measures": {**item.measures, "nut_to_edge_mm":
                                             item.measures["edge_mm"] + item.size_mm / 2 - nuts[item.tag].corner_radius_mm}})
        if item.tag in nuts and "edge_mm" in item.measures else item for item in features]
    return [run_rule(name, rule, used[name], project.rule_source(name), features,
                     params.thickness_mm, params.inside_bend_radius_mm)
            for name, rule in project.family.rules.items() if name in used]


def check_concept_dfm(
    params: ConceptParameters,
    mass_g: float,
    bbox_mm: tuple[float, float, float],
    features: list[Feature] | None = None,
    project: Project | None = None,
) -> DfmCheckResult:
    """Check one concept. A check without a measurement stays open, so the concept cannot pass."""
    project = project or load_project()
    dfm = project.spec.dfm
    violations: list[str] = []
    warnings: list[str] = []

    t = params.thickness_mm
    t_min, t_max = project.material["thickness_range_mm"]
    if not t_min <= t <= t_max:
        violations.append(f"{dfm.thickness_requirement}: Sheet thickness {t:g} mm outside {t_min:g} to {t_max:g} mm")

    place, envelope = project.envelope(params)
    for axis, value, limit in zip(("X", "Y", "Z"), bbox_mm, envelope):
        if value > limit + 1e-6:
            violations.append(f"{dfm.envelope.requirement}: {axis}={value:.2f} mm exceeds {place} limit {limit} mm")

    # Bare CAD mass is a lower bound for the complete part.
    max_mass = project.mass_limit_g
    if mass_g > max_mass:
        violations.append(f"{dfm.mass_requirement}: CAD mass {mass_g:.1f} g exceeds {max_mass:.1f} g{dfm.mass_basis}")

    results = run_rules(params, features, project)
    violations += [item.message for item in results if item.message]
    unevaluated = [item.label for item in results if item.status == "NOT_EVALUATED"]
    covered = {tag for item in results for tag in (*item.checked, *item.not_checked)}
    unevaluated += [f"No rule covers {item.tag}" for item in features or [] if item.tag not in covered]

    # Warning for tight margin on mass
    if not violations and not unevaluated and mass_g > 0.9 * max_mass:
        warnings.append(f"Mass {mass_g:.1f} g is within 10% of {max_mass:.1f} g ceiling")

    metrics = {"mass_g": round(mass_g, 2)}
    for item in results:
        if (key := project.family.rules[item.rule].metric) and item.limit_mm is not None:
            metrics[key] = round(item.limit_mm, 2)
    return DfmCheckResult(
        concept_id=params.concept_id,
        passed=not violations and not unevaluated,
        violations=violations,
        warnings=warnings,
        unevaluated_checks=unevaluated,
        metrics=metrics,
    )
