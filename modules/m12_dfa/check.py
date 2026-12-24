"""M12: assembly and joining of one concept in a run.

Tool access is checked in 3D: the nutrunner envelope of the requirements (a cylinder) is swept along each bolt axis
from the seating face and intersected with the STEP solid. Weld-nut position uses M4's rule results. Mistake-proofing
asks whether the locating holes still meet their pins when the part is turned round or replaced by its mirror image.
The assembly sequence and instruction sheet are written from the assembly file and the requirements; nothing new is
assumed in them. Mating parts are not modelled, so a pass is for the bracket alone.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import yaml

from core.project import Project, load_project
from modules.ai_layer import draft
from modules.m11_dfm.check import _concept, load_concept, rule_rows

REPORT = "m12_report.json"
SHEET = "m12_assembly_instructions.md"
MATCH_MM = 0.05


def _value(project: Project, item):
    return project.lookup(item) if isinstance(item, str) else item


def tool_access(solid, feature, approach, thickness: float, diameter: float, length: float) -> dict:
    """Interference of the tool cylinder with the part, and the largest cylinder that would fit."""
    from build123d import Axis, Cylinder, Location, Plane, Vector

    axis = Vector(*approach).normalized()
    start = Vector(*feature.position_mm) + axis * (thickness / 2 + 0.05)

    def overlap(radius: float) -> float:
        plane = Plane(origin=start, z_dir=axis)
        tool = plane.location * Cylinder(radius, length, align=None)
        common = solid & tool
        return sum(s.volume for s in common.solids()) if common else 0.0

    blocked = overlap(diameter / 2)
    low, high = 0.0, diameter / 2
    if blocked > 1e-6:
        for _ in range(12):
            mid = (low + high) / 2
            low, high = (mid, high) if overlap(mid) <= 1e-6 else (low, mid)
        fits = low
    else:
        fits = diameter / 2
    return {"hole": feature.tag, "approach": list(approach), "tool_diameter_mm": diameter, "tool_length_mm": length,
            "interference_mm3": round(blocked, 3), "largest_clear_diameter_mm": round(2 * fits, 2),
            "status": "PASS" if blocked <= 1e-6 else "FAIL"}


def _pattern(features, tags):
    found = {f.tag: f for f in features}
    missing = [t for t in tags if t not in found]
    return [(t, found[t].kind, np.array(found[t].position_mm[:2]), found[t].size_mm) for t in tags if t in found], missing


def _fits_after(points, transform) -> bool:
    """True when every moved hole lands on a hole of the same size (a pin of that size enters it)."""
    for _, _, xy, size in points:
        moved = transform(xy)
        if not any(np.linalg.norm(moved - other) <= MATCH_MM and math.isclose(size, osize, abs_tol=MATCH_MM)
                   for _, _, other, osize in points):
            return False
    return True


def mistake_proofing(features, locators: list[str]) -> dict:
    """Can the foot go on the floor pins turned round (180 degrees about the bolt) or as its mirror image?"""
    points, missing = _pattern(features, locators)
    if missing or len(points) < 2:
        return {"status": "NOT_EVALUATED", "reason": f"Locating features missing from M4: {missing}"}
    centre = points[0][2]  # the floor bolt is the turning point: the foot is bolted there
    turned = _fits_after(points, lambda p: 2 * centre - p)
    # A mirror line through the bolt that maps the pattern onto itself must send each locator to itself or to another
    # one, so it runs along a locator or along the bisector of two of them. Try those lines and the ones across them.
    units = [v / np.linalg.norm(v) for v in (xy - centre for _, _, xy, _ in points[1:]) if np.linalg.norm(v) > MATCH_MM]
    lines = [a + b for i, a in enumerate(units) for b in units[i:]]
    lines = [u / np.linalg.norm(u) for u in lines if np.linalg.norm(u) > 1e-9]
    lines += [np.array([-u[1], u[0]]) for u in lines]
    mirrored, line = False, None
    for direction in lines:
        def reflect(p, u=direction):
            v = p - centre
            return centre + 2 * np.dot(v, u) * u - v
        if _fits_after(points, reflect):
            mirrored, line = True, direction.round(3).tolist()
            break
    pattern = [{"hole": t, "kind": k, "xy_mm": xy.round(3).tolist(), "size_mm": s} for t, k, xy, s in points]
    findings = []
    if turned:
        findings.append("The foot fits its floor pins turned 180 degrees about the floor bolt.")
    if mirrored:
        findings.append("The mirror-image foot fits the same floor pins (mirror line through the floor bolt along "
                        f"{line}). A left foot can go where a right foot belongs, unless both are the same part.")
    return {"status": "FAIL" if findings else "PASS", "pattern": pattern, "turned_fits": turned,
            "mirror_fits": mirrored, "findings": findings,
            "fix": ("Make the hole pattern asymmetric about the floor bolt. Located and sloped L templates support "
                    "locator_slot_x_offset_mm to move the slot independently. This changes the mating interface "
                    "and requires matching floor locator geometry and engineering review.")
            if findings else None}


def weld_nuts(rows: list[dict], project: Project, fasteners: list[dict]) -> list[dict]:
    nuts = project.spec.dfm.weld_nuts
    out = []
    for item in (f for f in fasteners if f["joint"] == "weld_nut"):
        nut = nuts.get(item["hole"])
        mine = [r for r in rows if r["feature"] == item["hole"] and "nut" in r["rule"]]
        out.append({"hole": item["hole"], "across_flats_mm": nut.across_flats_mm if nut else None,
                    "rules": mine, "status": ("NOT_EVALUATED" if nut is None or not mine else
                                              "FAIL" if any(r["status"] == "FAIL" for r in mine) else "PASS"),
                    "reason": None if nut and mine else
                    "The project gives no weld-nut rule for this hole, or it leaves it out (project.yaml leave_out_rules)."})
    return out


def instruction_sheet(concept: str, steps: list[dict], torque: tuple[float, float], bolt: str,
                      tool: tuple[float, float], access: list[dict], proofing: dict, notes: dict,
                      operator_note: dict | None = None) -> str:
    lines = [f"# Assembly instructions: {concept}", "",
             "Draft from M12. Engineer approval pending. Mating parts are not modelled.", "",
             "| Step | Who | Joint | Fastener | Tool | Torque | Check |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for s in steps:
        acc = next(a for a in access if a["hole"] == s["hole"])
        lines.append(f"| {s['step']} | {s['by']} | Foot `{s['hole']}` to {s['into']} | {bolt}"
                     f"{' into the projection-welded nut' if s['joint'] == 'weld_nut' else ''} | Nutrunner and socket, "
                     f"one straight approach (envelope Ø{tool[0]:g} × {tool[1]:g} mm: {acc['status']}) | "
                     f"{torque[0]:g} ± {torque[1]:g} N·m | {notes.get('check', 'Torque audit after installation')} |")
    if notes.get("before"):
        lines += ["", "## Before fitting", "", *[f"- {item}" for item in notes["before"]]]
    if proofing.get("findings"):
        lines += ["", "## Error-proofing warning", "", *[f"- {f}" for f in proofing["findings"]]]
    return "\n".join(lines) + "\n"


def check_run(run: Path, assembly_path: Path, *, concept_id: str | None = None, project: Project | None = None,
              out: Path | None = None) -> dict:
    from build123d import import_step

    spec = yaml.safe_load(assembly_path.read_text(encoding="utf-8"))
    project = project or load_project(spec["project"])
    params, features = load_concept(run, concept_id, project)
    cid = _concept(run, concept_id)
    out = out or run / "m12_dfa"
    out.mkdir(parents=True, exist_ok=True)
    solid = import_step(str(run / "m4_concepts" / f"{cid}.step"))
    diameter, length = float(_value(project, spec["tool"]["diameter_mm"])), float(_value(project, spec["tool"]["length_mm"]))
    torque = (float(_value(project, spec["torque"]["nominal_Nm"])), float(_value(project, spec["torque"]["tolerance_Nm"])))
    bolt = str(_value(project, spec["bolt"]))
    by_tag = {f.tag: f for f in features}
    access = [tool_access(solid, by_tag[item["hole"]], item["approach"], params.thickness_mm, diameter, length)
              for item in spec["fasteners"]]
    rows = rule_rows(params, features, project)
    nuts = weld_nuts(rows, project, spec["fasteners"])
    proofing = mistake_proofing(features, spec["locators"])
    facts = [f"Step {st['step']}: {st['by']} fits {st['hole']} to {st['into']} with {_value(project, spec['bolt'])}"
             + (" into the weld nut" if st["joint"] == "weld_nut" else "") + "." for st in sorted(spec["fasteners"], key=lambda x: x["step"])]
    facts += [f"Tightening torque {float(_value(project, spec['torque']['nominal_Nm'])):g} ± "
              f"{float(_value(project, spec['torque']['tolerance_Nm'])):g} N·m.",
              *[f"Tool access at {a['hole']}: {a['status']}." for a in access], *proofing.get("findings", [])]
    operator_note = draft("Write a short note for the assembly operator on the order of work, the torque and what to "
                          "watch for.", facts, "", module="M12", step="operator_note", run=run, project=project)
    if proofing.get("findings"):
        proofing["explanation"] = draft(
            "Explain to the engineer what the error-proofing problem is and what the fix is.",
            [*proofing["findings"], proofing["fix"]], proofing["fix"], module="M12", step="error_proofing", run=run,
            project=project)
    steps = sorted(spec["fasteners"], key=lambda s: s["step"])
    (out / SHEET).write_text(instruction_sheet(cid, steps, torque, bolt, (diameter, length), access, proofing,
                                               spec.get("instruction_notes", {}), operator_note),
                             encoding="utf-8")

    reqs = spec["requirements"]
    def worst(items):
        states = {i["status"] for i in items}
        return "FAIL" if "FAIL" in states else "NOT_EVALUATED" if "NOT_EVALUATED" in states or not items else "PASS"
    requirements = (
        [{"req_id": r, "module": "M12", "status": worst(access),
          "evidence": "; ".join(f"{a['hole']}: Ø{diameter:g} tool {a['status']}" for a in access)} for r in reqs["tool_access"]]
        + [{"req_id": r, "module": "M12", "status": worst(nuts), "evidence": "M4 weld-nut rules"} for r in reqs["weld_nut"]]
        + [{"req_id": r, "module": "M12", "status": proofing["status"],
            "evidence": " ".join(proofing.get("findings") or ["Locating pattern does not fit turned or mirrored."])}
           for r in reqs["mistake_proofing"]]
        + [{"req_id": r, "module": "M12", "status": "DRAFTED", "evidence": SHEET} for r in reqs["sequence"]])
    report = {
        "schema_name": "vaiper.m12_report", "schema_version": "0.1.0", "run": run.name, "concept_id": cid,
        "assembly_file": str(assembly_path).replace("\\", "/"), "tool_access": access, "weld_nuts": nuts,
        "mistake_proofing": proofing, "sequence": steps, "instruction_sheet": SHEET, "operator_note": operator_note, "requirements": requirements,
        "not_checked": [f"Clearance to {', '.join(sorted({f['into'] for f in spec['fasteners']}))}: no mating CAD in the run.",
                        "Weld-nut height and weld projections: no nut catalogue in the run."],
        "engineer_gate": {"status": "PENDING", "decision": "Approve the sequence and any fix; corrected CAD goes through M11 apply."},
    }
    (out / REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
