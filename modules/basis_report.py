"""The engineering basis of a run: where its inputs come from, and three checks on what its numbers can claim."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import ValidationError

from core.basis import LEVELS, MODULES, basis_report
from core.project import Project
from modules.m5_screening.scoring import check_ranking
from modules.m6_dfmea.priority_table import starting_priorities
from modules.m7_dvp.samples import sample_check
from schemas.pipeline import ScreeningResult

JSON_NAME, TEXT_NAME = "engineering_basis.json", "engineering_basis.md"
CHECKS = {"M5": "Is the ranking firm?", "M6": "What priority do the starting ratings give?", "M7": "What can the samples show?"}


def run_checks(run_dir: Path, project: Project) -> dict:
    """The three checks on saved results. A result that is missing or too old to read is left out, not passed."""
    checks = {"M6": starting_priorities(project)}
    screening, plan = run_dir / "m5_screening" / "screening_result.json", run_dir / "m7_dvp" / "dvp_package.json"
    try:
        checks["M5"] = check_ranking(ScreeningResult.model_validate_json(screening.read_text(encoding="utf-8")), project)
    except (OSError, ValidationError):
        pass
    try:
        checks["M7"] = sample_check(json.loads(plan.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError):
        pass
    return checks


def format_basis(report: dict) -> str:
    """The report as text, with the weakest items of each module first."""
    order = list(LEVELS)
    lines = [f"# Engineering basis: {report['project']}", "",
             "This lists where each input comes from. It is not an approval, and it changes no result.", "",
             *([f"**Not from the RFQ** marks a value that the received requirements document does not give ({marked} items).", ""]
               if (marked := sum(bool(row.get("not_from_document")) for row in report["items"])) else []),
             "| Module | " + " | ".join(LEVELS.values()) + " |", "|---|" + "---|" * len(LEVELS)]
    lines += [f"| {module} {name} | " + " | ".join(str(report["counts"][module][level]) for level in LEVELS) + " |"
              for module, name in MODULES.items()]
    for module, name in MODULES.items():
        lines += ["", f"## {module} {name}", ""]
        if findings := report.get("checks", {}).get(module, {}).get("findings"):
            lines += [f"**{CHECKS[module]}**", "", *[f"- {finding}" for finding in findings], ""]
        elif module in CHECKS and "checks" in report:
            lines += [f"**{CHECKS[module]}** Not checked. The saved result is missing or cannot be read.", ""]
        lines += ["| Item | Value | Level | What the sources say | What is missing | Sources |", "|---|---|---|---|---|---|"]
        for row in sorted((row for row in report["items"] if row["module"] == module), key=lambda row: order.index(row["level"])):
            sources = ", ".join(f"[{item['title']}]({item['link']})" if item["link"] else item["title"] for item in row["sources"])
            assumed = f"The requirements document calls this assumed ({', '.join(item['id'] for item in row['assumed'])})." if row["assumed"] else ""
            outside = f"**Not from the RFQ.** {row['not_from_document']}" if row.get("not_from_document") else ""
            cells = [row["name"], row["value"], LEVELS[row["level"]], row["says"],
                     " ".join(filter(None, [outside, row["differs"], row["gap"], assumed])), sources]
            lines.append("| " + " | ".join(str(cell).replace("|", "/") for cell in cells) + " |")
    return "\n".join(lines) + "\n"


def write_run_basis(run_dir: Path, project: Project) -> list[Path]:
    """Save the basis of a run next to its results."""
    report = {**basis_report(project), "checks": run_checks(run_dir, project)}
    saved = [run_dir / JSON_NAME, run_dir / TEXT_NAME]
    saved[0].write_text(json.dumps(report, indent=2), encoding="utf-8")
    saved[1].write_text(format_basis(report), encoding="utf-8")
    return saved
