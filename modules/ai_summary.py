"""AI-drafted summary of M9 to M13 for one run: one short paragraph per module from its own report.

    python -m modules.ai_summary runs/<run>

Each paragraph is checked by ``modules.ai_layer``: a draft that states a number or code the report does not is
replaced by the rule-based sentence. The output is a draft for the engineer, marked with where each paragraph came from.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from core.project import run_project
from modules.ai_layer import draft

OUT = "ai_summary"


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _num(value, digits: int = 4) -> str:
    return "none" if value is None else f"{float(value):.{digits}g}"


def m9_facts(report: dict) -> list[str]:
    facts = []
    for case in report["cases"]:
        checks = "; ".join(f"{c['metric']} {_num(c['value'])} {c['unit']} against {c['operator']} {c['limit']:g} "
                           f"{c['unit']}: {c['status']}" for c in case["criteria"])
        facts.append(f"{case['dvp_id']} ({', '.join(case['req_ids'])}): solver {case['solver_status']}, "
                     f"acceptance {case['acceptance_outcome']}" + (f"; {checks}" if checks else "") +
                     (" (screening only)" if case["screening_only"] else "") + ".")
    return facts


def m10_facts(report: dict) -> list[str]:
    opt = report.get("optimum")
    facts = [f"{report['doe']['points']} design points; {report['search']['candidates_meeting_worst_case']} candidates "
             "met every gate at the worse side of the thickness tolerance."]
    if not opt:
        return facts + ["No candidate passed the robust check."]
    facts.append(f"Robust optimum mass {_num(opt['mass_g'], 5)} g with " +
                 ", ".join(f"{k[:-3].replace('_', ' ')} {v} mm" if k.endswith("_mm") else f"{k} {v}"
                           for k, v in opt["values"].items()) + ".")
    facts += [f"{c['gate']} {_num(c['value'])} {c['unit']} against {c['operator']} {c['limit']:g} {c['unit']} "
              f"({c['basis']}): {c['status']}." for c in opt["checks"]]
    facts.append(f"CalculiX confirmation: {report['confirmation']['status']}.")
    return facts


def m11_facts(report: dict) -> list[str]:
    facts = [f"{report['summary']['PASS']} rule checks pass and {report['summary']['FAIL']} fail.",
             f"Flat pattern: {report['flat_pattern']['status']}" + (f" ({report['flat_pattern']['reason']})"
                                                                     if report["flat_pattern"].get("reason") else "") + "."]
    facts += [f"Smallest margin: {r['label']} at {r['feature']}, {_num(r['margin_mm'])} mm." for r in report["tightest"][:3]]
    facts += [f"Springback overbend {s['overbend_deg']} degrees at {s['bend']}." for s in report["springback"]]
    facts.append(f"{len(report['fixes'])} proposed fixes.")
    return facts


def m12_facts(report: dict) -> list[str]:
    facts = [f"Tool access at {a['hole']}: {a['status']}, interference {a['interference_mm3']} mm3." for a in report["tool_access"]]
    facts.append(f"Mistake-proofing: {report['mistake_proofing']['status']}.")
    facts += report["mistake_proofing"].get("findings", [])
    facts += [f"Weld nut at {n['hole']}: {n['status']}." for n in report["weld_nuts"]]
    return facts


def m13_facts(report: dict) -> list[str]:
    facts = [f"{p['feature']}: {round(100 * p['share_within_tolerance'], 2)} % within the Ø{p['position_tolerance_dia_mm']:g} mm "
             f"position tolerance, {p['status']}" + (f", bends between it and datum B: {', '.join(p['bends_between'])}"
                                                    if p["bends_between"] else "") + "." for p in report["hole_positions"]]
    if report.get("coplanarity"):
        c = report["coplanarity"]
        facts.append(f"Coplanarity over {c['feet']} feet within {c['limit_mm']:g} mm: {c['status']}.")
    facts.append(f"Bolt fit: {report['floor_fastener']['status']}.")
    facts.append("Draft drawing written: " + ", ".join(report["files"].values()) + ".")
    return facts


MODULES = {
    "M9": ("m9_results/m9_report.json", m9_facts, "the CAE results"),
    "M10": ("m10_optimisation/m10_report.json", m10_facts, "the design optimisation"),
    "M11": ("m11_dfm/m11_report.json", m11_facts, "the sheet-metal manufacturability check"),
    "M12": ("m12_dfa/m12_report.json", m12_facts, "the assembly check"),
    "M13": ("m13_tolerancing/m13_report.json", m13_facts, "the tolerance stack and drawing"),
}


def summarise(run: Path) -> dict:
    project = run_project(run)
    out = {"run": run.name, "created_at": datetime.now(timezone.utc).isoformat(), "modules": {}}
    for module, (rel, facts_of, what) in MODULES.items():
        report = _read(run / rel)
        if report is None:
            continue
        facts = facts_of(report)
        fallback = " ".join(facts)
        out["modules"][module] = {
            "facts": facts,
            **draft(f"Summarise {what} for the engineer in two or three sentences: the main result first, then "
                    "anything that failed or is still open.", facts, fallback, module=module, step="summary",
                    run=run, project=project)}
    (run / f"{OUT}.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    lines = [f"# AI-drafted summary: {run.name}", "",
             "Draft for engineer review. Each paragraph says whether the local model wrote it (checked against the "
             "module's report) or the rules did.", ""]
    for module, item in out["modules"].items():
        origin = f"AI draft, {item['model']}, checked" if item["source"] == "model" else "rule-based text"
        lines += [f"## {module}", "", item["text"], "", f"*{origin}*", ""]
    (run / f"{OUT}.md").write_text("\n".join(lines), encoding="utf-8")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    out = summarise(args.run)
    for module, item in out["modules"].items():
        print(f"[{module}] {item['source']}: {item['text'][:150]}" + (f"  ({item['reason']})" if item.get("reason") else ""))
    print(f"Wrote {args.run / (OUT + '.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
