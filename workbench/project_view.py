"""What the workbench page needs to know about the part of a run."""

from __future__ import annotations

from pathlib import Path

from core.project import APPROVED_LINES, Project, load_project, run_project

CORE = ("thickness_mm", "height_mm", "base_length_mm", "base_width_mm")


def project_of(path: Path, request: dict) -> Project:
    """The project of a run. A run that has not written its manifest yet is known by its request."""
    if request.get("project") and not (path / "run_manifest.json").is_file():
        project = load_project(request["project"])
        lines = path / APPROVED_LINES
        return project.with_approved(lines) if lines.is_file() else project
    return run_project(path)


def requirement_wording(project: Project) -> dict:
    """The document's text for each requirement, with the assumptions its values rest on."""
    if not (wording := project.wording):
        return {}
    return {req_id: {
        "text": item.text,
        "source": ", ".join(item.source_tags),
        "assumptions": [{"id": key, **wording.assumptions[key].model_dump()} for key in item.assumption_ids
                        if key in wording.assumptions],
        "assumed_value": "assumed" in item.text,
        "in_run": req_id in project.requirements["requirements"],
    } for req_id, item in wording.requirements.items()}


def project_view(project: Project) -> dict:
    """Labels, slider ranges and notes, all from the project and its family pack."""
    spec, text, family = project.spec, project.spec.workbench, project.family.spec
    dimensions = {}
    for name, item in family.parameters.items():
        own = spec.parameters.get(name)
        if control := (own and own.control) or item.control:
            dimensions[name] = {"label": (own and own.label) or item.label, "min": control.min, "max": control.max,
                                "step": control.step, "unit": item.unit}
    force = project.load_case(spec.load_path.case)[spec.load_path.force]
    size = sum(value * value for value in force) ** 0.5
    working = [case for case in project.load_cases.cases if case.unload_after_load]
    loaded = project.interfaces("loaded")[0]
    return {
        "id": project.id,
        "name": spec.name,
        "requirement_wording": requirement_wording(project),
        "dimensions": dimensions,
        "templates": {name: {
            "label": item.label,
            "core": [key for key in item.editable if key in CORE],
            "extra": [key for key in item.editable if key not in CORE],
            "draft_locators": "draft_locators" in item.options,
        } for name, item in family.templates.items()},
        "mass_label": text.mass_label,
        "mass_limit_g": project.mass_limit_g,
        "load_path_caption": f"{spec.load_path.case} · {size / 1000:g} kN {text.load_path_label} · X–Z design plane",
        "cases_title": text.cases_title,
        "displacement_label": loaded.id.replace("_", " ").capitalize(),
        "locating": text.locating and {**text.locating.model_dump(), "tags": list(spec.cad_review.locating_features)},
        "case_notes": {key: project.fill(value) for key, value in text.case_notes.items()},
        "input_groups": {"thickness": "Minimum sheet thickness", "material": "Material coupon curve",
                         "fixture": "Fixture and measurement",
                         **{f"{key}_joint": value for key, value in text.joint_labels.items()}},
        "assembly_confirmation": text.assembly_confirmation,
        "working_load_requirements": sorted({req for case in working for req in project.requirement_ids(case.req_ids)}),
        "rig_test": project.verification.working_load.rig_test if project.verification.working_load else None,
    }
