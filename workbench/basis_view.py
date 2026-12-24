"""What the basis page shows: a project as it stands now, or a run as it was saved."""

from __future__ import annotations

import json
from pathlib import Path

from core.basis import LEVELS, MODULES, basis_report
from core.project import Project, available_projects, load_project, offered_projects, run_project
from modules.basis_report import CHECKS, JSON_NAME, run_checks


def basis_choices(runs: Path) -> list[dict]:
    """Every offered project, the default one first, then the runs that saved their basis, newest first."""
    default = load_project().id
    projects = sorted(offered_projects()[0], key=lambda project: (project.id != default, project.id))
    saved = sorted(runs.glob(f"*/{JSON_NAME}"), key=lambda path: path.stat().st_mtime, reverse=True)
    return [{"route": f"project/{project.id}", "label": project.spec.name} for project in projects] + \
        [{"route": f"run/{path.parent.name}", "label": f"Run {path.parent.name}"} for path in saved]


def _view(project: Project, report: dict) -> dict:
    return {**report, "project_name": project.spec.name, "levels": LEVELS, "modules": MODULES, "check_titles": CHECKS}


def project_basis(project_id: str) -> dict:
    project = next((item for item in available_projects()[0] if item.id == project_id), None)
    if project is None:
        raise FileNotFoundError("Project not found.")
    return _view(project, basis_report(project))


def run_basis(run: Path) -> dict:
    """The saved report of a run. A run from before this report existed shows today's records for its project.
    A run saved before "not from the RFQ" was recorded gets that mark on each item whose value is still the same."""
    project, saved = run_project(run), run / JSON_NAME
    report = json.loads(saved.read_text(encoding="utf-8")) if saved.is_file() else \
        {**basis_report(project), "checks": run_checks(run, project)}
    now = {row["id"]: row for row in basis_report(project)["items"]}
    for row in report["items"]:
        same = now.get(row["id"], {})
        row.setdefault("not_from_document", same.get("not_from_document", "") if same.get("value") == row["value"] else "")
    return _view(project, report)
