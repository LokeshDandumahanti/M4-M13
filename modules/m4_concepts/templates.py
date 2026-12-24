"""M4: build one concept from its family pack, export it and check it."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from build123d import export_step

from core.project import Project, load_project
from core.sheet import flat_report
from modules.m4_concepts.dfm_check import DfmCheckResult, check_concept_dfm, run_rules
from schemas.pipeline import ConceptArtifact, ConceptParameters


def generate_concept(
    params: ConceptParameters,
    out_dir: Path,
    load_path_image_path: str | None = None,
    *,
    project: Project | None = None,
    draft_locators: bool = False,
) -> tuple[ConceptArtifact, DfmCheckResult]:
    """Build parametric CAD, export STEP + metadata JSON, and run deterministic DFM check."""
    project = project or load_project()
    out_dir.mkdir(parents=True, exist_ok=True)
    build = project.family.builder(params.template_name)
    if draft_locators and "draft_locators" not in project.family.template(params.template_name).options:
        raise ValueError(f"Template '{params.template_name}' has no draft locator layout.")
    bp, features, regions = build(params, **({"draft_locators": True} if draft_locators else {}))

    solid = bp.part
    bb = solid.bounding_box()
    bbox_mm = (
        round(bb.max.X - bb.min.X, 3),
        round(bb.max.Y - bb.min.Y, 3),
        round(bb.max.Z - bb.min.Z, 3),
    )
    mass_g = round(solid.volume * project.material["density_kg_m3"] * 1e-6, 2)

    step_path = out_dir / f"{params.concept_id}.step"
    export_step(solid, str(step_path))

    meta_path = out_dir / f"{params.concept_id}_metadata.json"
    artifact = ConceptArtifact(
        parameters=params,
        step_path=str(step_path),
        script_path=str(Path(sys.modules[build.__module__].__file__)),
        mass_g=mass_g,
        bbox_mm=bbox_mm,
        tagged_regions=regions,
        load_path_image_path=load_path_image_path,
    )
    meta_path.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")

    dfm_res = check_concept_dfm(
        params=params,
        mass_g=mass_g,
        bbox_mm=bbox_mm,
        features=features,
        project=project,
    )
    (out_dir / f"{params.concept_id}_features.json").write_text(json.dumps({
        "concept_id": params.concept_id,
        "units": "mm",
        "features": [item.model_dump(mode="json") for item in features],
        "rules": [item.model_dump(mode="json") for item in run_rules(params, features, project)],
        "rules_not_used": [name for name in project.family.rules if name not in project.spec.dfm.rules],
    }, indent=2), encoding="utf-8")
    if sheet := project.family.sheets.get(params.template_name):
        source = project.spec.k_factor
        (out_dir / f"{params.concept_id}_flat.json").write_text(json.dumps(
            flat_report(sheet, params, project.lookup(source) if source else None), indent=2), encoding="utf-8")
    review = project.spec.cad_review
    tags = {region.tag for region in regions}
    if review.missing_locators and not set(review.locating_features) <= tags:
        if review.locators_required:
            dfm_res.violations.append(review.missing_locators)
            dfm_res.passed = False
        else:
            dfm_res.warnings.append(review.missing_locators)
    elif review.draft_locators and (draft_locators or project.family.template(params.template_name).draft_layout):
        dfm_res.warnings.append(review.draft_locators)
    dfm_res.warnings.extend(review.open_items)
    if welds := [item for item in features if item.kind == "weld"]:
        dfm_res.warnings.append(
            "ASSUMPTION: " + ", ".join(f"{item.tag} ({item.size_mm:.1f} mm)" for item in welds) + " join the full sheet thickness. "
            "Weld size, weld strength, heat effects and distortion are not checked.")
    if pressed := [item for item in features if item.kind in ("pressed", "bend_rib")]:
        dfm_res.warnings.append(
            "ASSUMPTION: " + ", ".join(
                f"{item.tag} ({item.measures['depth_mm']:.1f} mm deep, sheet {item.measures['stretch_pct']:.0f}% longer on average)"
                for item in pressed) + " keep the full sheet thickness. A press thins the sheet there, more in some places than the "
            "average, so mass, stiffness and strength can be lower than calculated. Splitting is not checked.")
        if any(item.kind == "bend_rib" for item in pressed):
            dfm_res.warnings.append("ASSUMPTION: a rib across a bend meets the flat sheet at a sharp corner in the model. "
                                    "Stress along that corner is not reliable.")
    return artifact, dfm_res
