"""Status of every requirement in a run, from M9 to M13 (the RTM update of the pipeline modules document).

    python -m scripts.requirement_status runs/<run>

Reads m9_results/m9_report.json and the M10 to M13 reports that exist, and writes requirement_status.json and
requirement_status.md in the run. A requirement no module has evidence for is listed as NO_EVIDENCE, never as a pass.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from core.project import load_project

REPORTS = {"M10": "m10_optimisation/m10_report.json", "M11": "m11_dfm/m11_report.json",
           "M12": "m12_dfa/m12_report.json", "M13": "m13_tolerancing/m13_report.json"}
# Worst first: the combined status of a requirement is the worst of its lines.
ORDER = ["FAIL", "NOT_EVALUATED", "OPEN", "INCOMPLETE", "SCREENED_PASS", "DRAFTED", "PASS"]


def m9_lines(run: Path) -> list[dict]:
    path = run / "m9_results" / "m9_report.json"
    if not path.is_file():
        return []
    lines = []
    for case in json.loads(path.read_text(encoding="utf-8"))["cases"]:
        outcome = case["acceptance_outcome"]
        status = {"PASS": "SCREENED_PASS" if case["screening_only"] else "PASS", "FAIL": "FAIL",
                  "INCOMPLETE": "INCOMPLETE"}.get(outcome, "NOT_EVALUATED")
        values = "; ".join(f"{c['metric']} {c['value'] if c['value'] is None else round(c['value'], 3)} {c['operator']} "
                           f"{c['limit']} {c['unit']}: {c['status']}" for c in case["criteria"]) or outcome
        lines += [{"req_id": r, "module": "M9", "status": status, "evidence": f"{case['dvp_id']}: {values}"}
                  for r in case["req_ids"]]
    return lines


def collect(run: Path, project=None) -> dict:
    project = project or load_project()
    ids = list(project.requirements["requirements"])
    lines = m9_lines(run)
    found = {"M9": bool(lines)}
    m10 = None
    for module, rel in REPORTS.items():
        path = run / rel
        found[module] = path.is_file()
        if not path.is_file():
            continue
        report = json.loads(path.read_text(encoding="utf-8"))
        if module == "M10":
            # M10 proposes a new variant. Its lines describe that variant, not the concept of this run.
            m10 = {"optimum": (report.get("optimum") or {}).get("name"), "requirements": report.get("requirements", [])}
            continue
        lines += report.get("requirements", [])
    rows = []
    for req in ids:
        mine = [line for line in lines if line["req_id"] == req]
        status = min((line["status"] for line in mine), key=lambda s: ORDER.index(s) if s in ORDER else 1) if mine else "NO_EVIDENCE"
        rows.append({"req_id": req, "status": status, "lines": mine})
    extra = sorted({line["req_id"] for line in lines} - set(ids))
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {"run": run.name, "modules_found": found, "m10_variant": m10, "requirements": len(ids), "counts": counts, "rows": rows,
            "ids_not_in_requirements": extra}


def markdown(status: dict) -> str:
    lines = [f"# Requirement status: {status['run']}", "",
             "Modules read: " + ", ".join(f"{m} {'yes' if ok else 'no'}" for m, ok in status["modules_found"].items()), "",
             " · ".join(f"{k} {v}" for k, v in sorted(status["counts"].items())), "",
             "| Requirement | Status | Evidence |", "| --- | --- | --- |"]
    for row in status["rows"]:
        if row["lines"]:
            evidence = "<br>".join(f"{l['module']} {l['status']}: {l['evidence']}" for l in row["lines"])
            lines.append(f"| {row['req_id']} | {row['status']} | {evidence.replace('|', '/')} |")
    lines += ["", f"{status['counts'].get('NO_EVIDENCE', 0)} requirements have no evidence from M9 to M13 yet."]
    if status.get("m10_variant"):
        lines += ["", f"## M10 variant {status['m10_variant']['optimum']} (not this concept)", "",
                  "| Requirement | Status | Evidence |", "| --- | --- | --- |"]
        lines += [f"| {l['req_id']} | {l['status']} | {l['evidence']} |" for l in status["m10_variant"]["requirements"]]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    status = collect(args.run)
    (args.run / "requirement_status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    (args.run / "requirement_status.md").write_text(markdown(status), encoding="utf-8")
    print(f"{status['requirements']} requirements: {status['counts']}")
    print(f"Wrote {args.run / 'requirement_status.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
