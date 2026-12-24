"""M11: sheet-metal manufacturability of one concept in a run.

Every forming rule the project uses is applied to every feature it covers, with M4's own rule engine, so the limits
and their requirements are the project's. The part is unfolded with the sheet description and written as DXF. Bend
allowance and springback come from stated K-factor, material and radius; nothing here is a new limit. Failed rules
get a proposed parameter change, found by rebuilding the part, which an engineer approves before ``apply`` uses it.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import yaml

from core.features import Feature, run_rule
from core.project import Project, load_project
from core.sheet import K_RANGE, SheetPart
from modules.ai_layer import draft
from modules.m4_concepts.templates import generate_concept

REPORT = "m11_report.json"
STEPS = {"thickness_mm": 0.05}  # parameter steps for the fix search; others use 0.5 mm
DEFAULT_STEP = 0.5


def _concept(run: Path, concept_id: str | None) -> str:
    if concept_id:
        return concept_id
    report = run / "m8_cae" / "mesh_report.json"
    if report.is_file():
        return json.loads(report.read_text(encoding="utf-8"))["concept_id"]
    return json.loads((run / "m5_screening" / "screening_result.json").read_text(encoding="utf-8"))["selected_concept_id"]


def load_concept(run: Path, concept_id: str | None, project: Project):
    cid = _concept(run, concept_id)
    meta = json.loads((run / "m4_concepts" / f"{cid}_metadata.json").read_text(encoding="utf-8"))
    params = project.concept(meta["parameters"])
    path = run / "m4_concepts" / f"{cid}_features.json"
    features = ([Feature.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))["features"]]
                if path.is_file() else None)
    return params, features


def _with_nut_measure(features: list[Feature], project: Project) -> list[Feature]:
    """The same weld-nut corner distance M4 adds before it runs the rules."""
    nuts = project.spec.dfm.weld_nuts
    return [item.model_copy(update={"measures": {**item.measures, "nut_to_edge_mm":
                                                 item.measures["edge_mm"] + item.size_mm / 2 - nuts[item.tag].corner_radius_mm}})
            if item.tag in nuts and "edge_mm" in item.measures else item for item in features]


def rule_rows(params, features: list[Feature] | None, project: Project) -> list[dict]:
    """One row per rule and feature. M4 reports only the feature with the least margin; this keeps all of them."""
    used = project.spec.dfm.rules
    if features is None:
        return [{"rule": name, "label": rule.label, "requirement": used[name].requirement, "feature": None,
                 "status": "NOT_EVALUATED", "reason": "M4 wrote no features for this concept."}
                for name, rule in project.family.rules.items() if name in used]
    features = _with_nut_measure(features, project)
    rows = []
    for name, rule in project.family.rules.items():
        if name not in used:
            continue
        for item in (f for f in features if f.kind in rule.kinds):
            result = run_rule(name, rule, used[name], project.rule_source(name), [item],
                              params.thickness_mm, params.inside_bend_radius_mm)
            if result.status == "NOT_APPLICABLE":
                continue
            margin = None
            if result.value_mm is not None and result.limit_mm is not None:
                margin = round(result.value_mm - result.limit_mm if rule.bound == "at_least"
                               else result.limit_mm - result.value_mm, 4)
            rows.append({"rule": name, "label": rule.label, "requirement": result.requirement, "feature": item.tag,
                         "kind": item.kind, "value_mm": result.value_mm, "limit_mm": result.limit_mm,
                         "bound": rule.bound, "margin_mm": margin, "status": result.status,
                         "reason": result.message or (result.not_checked.get(item.tag) if result.not_checked else None)})
    return rows


def springback(params, bends: list[dict], project: Project) -> list[dict]:
    """Overbend to reach each bend angle after springback, for a sheet at the specified minimum yield.

    R_i / R_f = 4x^3 - 3x + 1 with x = R_i * Y / (E * t), and the neutral line keeps its length:
    (R_i + t/2) * a_i = (R_f + t/2) * a_f. Higher yield springs back more, so the tool angle comes from first articles.
    """
    mat = project.material
    e, y, t, r = mat["E_MPa"], mat["min_yield_MPa"], params.thickness_mm, params.inside_bend_radius_mm
    x = r * y / (e * t)
    ratio = 4 * x ** 3 - 3 * x + 1
    rf = r / ratio
    rows = []
    for bend in bends:
        target = bend["angle_deg"]
        tool = target * (rf + t / 2) / (r + t / 2)
        rows.append({"bend": bend["tag"], "target_deg": target, "tool_deg": round(tool, 3),
                     "overbend_deg": round(tool - target, 3), "yield_MPa": y, "basis": "specified minimum yield"})
    return rows


def flat_patterns(params, project: Project, k_factor: float | None) -> dict:
    """Flat pattern at the stated K-factor, or at both ends of the usual range when none is stated."""
    sheet = project.family.sheets.get(params.template_name)
    if sheet is None:
        return {"status": "NOT_EVALUATED",
                "reason": f"Template '{params.template_name}' is coded, not described as a sheet, so it cannot be "
                          "unfolded. A one-blank stamping is not shown (HANDOFF section 16)."}
    part = SheetPart(sheet, params)
    ks = [k_factor] if k_factor is not None else list(K_RANGE)
    try:
        flats = {f"{k:g}": part.flat(k) for k in ks}
    except ValueError as error:
        return {"status": "FAIL", "reason": str(error)}
    return {"status": "CALCULATED" if k_factor is not None else "RANGE_ONLY",
            "reason": None if k_factor is not None else "No K-factor is stated for this sheet and press.",
            "k_factors": ks, "flats": flats}


def write_dxf(flat: dict, path: Path) -> Path:
    """Cut contour with holes on layer CUT, bend lines on layer BEND. Welded plates sit beside the strip."""
    from build123d import Circle, ExportDXF, Face, Line, Location, Polyline, Pos, SlotCenterPoint, Unit, make_face

    def face(points):
        return make_face(Polyline(*[(x, y) for x, y in points], close=True))

    blank = None
    for outline in [*flat["panels"].values(), *(b["strip"] for b in flat["bends"])]:
        piece = face(outline)
        blank = piece if blank is None else blank.fuse(piece)
    for hole in flat["holes"]:
        if "slot_ends" in hole:
            (x1, y1), (x2, y2) = hole["slot_ends"]
            cut = SlotCenterPoint(((x1 + x2) / 2, (y1 + y2) / 2), (x2, y2), hole["diameter_mm"])
        else:
            cut = Pos(*hole["centre"]) * Circle(hole["diameter_mm"] / 2)
        blank = blank - cut.faces()[0] if hasattr(cut, "faces") else blank - cut
    for notch in flat.get("reliefs", []):
        blank = blank - face(notch["outline"])
    exporter = ExportDXF(unit=Unit.MM)
    exporter.add_layer("CUT")
    exporter.add_layer("BEND")
    exporter.add_shape(blank, layer="CUT")
    offset = flat["blank_mm"][0] + 10.0
    for plate in flat.get("plates", {}).values():
        exporter.add_shape(Location((offset, 0, 0)) * face(plate["outline"]), layer="CUT")
        offset += plate["blank_mm"][0] + 10.0
    for bend in flat["bends"]:
        exporter.add_shape(Line(*bend["line"]), layer="BEND")
    exporter.write(path)
    return path


def _measure(params, project: Project, rule: str, feature: str) -> float | None:
    build = project.family.builder(params.template_name)
    _, features, _ = build(params)
    rows = [r for r in rule_rows(params, features, project) if r["rule"] == rule and r["feature"] == feature]
    return rows[0]["margin_mm"] if rows else None


def _failures(params, project: Project) -> set[str]:
    _, features, _ = project.family.builder(params.template_name)(params)
    return {f"{r['rule']} at {r['feature']}" for r in rule_rows(params, features, project) if r["status"] == "FAIL"}


def propose_fixes(params, rows: list[dict], project: Project, max_steps: int = 20) -> list[dict]:
    """For each failed rule, the editable parameter that clears it without failing another rule, in the fewest steps.

    Every option is checked by rebuilding the part. A change that clears this rule but fails another is offered only
    when no clean change exists, and its new failures are listed.
    """
    editable = project.family.template(params.template_name).editable
    before = _failures(params, project)
    proposals = []
    for row in (r for r in rows if r["status"] == "FAIL"):
        options = []
        for name in editable:
            step = STEPS.get(name, DEFAULT_STEP)
            for sign in (1, -1):
                current = getattr(params, name)
                for n in range(1, max_steps + 1):
                    value = round(current + sign * n * step, 3)
                    try:
                        trial = project.concept({**params.model_dump(), name: value})
                        margin = _measure(trial, project, row["rule"], row["feature"])
                    except Exception:
                        break
                    if margin is not None and margin >= 0:
                        new = sorted(_failures(trial, project) - before)
                        options.append({"parameter": name, "from": current, "to": value, "steps": n,
                                        "margin_mm": margin, "new_failures": new})
                        break
        if not options:
            proposals.append({**{k: row[k] for k in ("rule", "feature", "requirement")}, "status": "NO_FIX_FOUND",
                              "reason": f"No single editable parameter cleared it within {max_steps} steps."})
            continue
        best = min(options, key=lambda o: (len(o["new_failures"]) > 0, o["steps"]))
        new_fails = best["new_failures"]
        proposals.append({"rule": row["rule"], "feature": row["feature"], "requirement": row["requirement"],
                          "status": "PROPOSED" if not new_fails else "PROPOSED_WITH_NEW_FAILURES",
                          "parameter": best["parameter"], "from": best["from"], "to": best["to"],
                          "margin_after_mm": best["margin_mm"], "new_failures": new_fails,
                          "alternatives": len(options) - 1,
                          "reason": f"{row['label']} at {row['feature']} is {row['value_mm']} mm against "
                                    f"{row['limit_mm']} mm. Changing {best['parameter']} from {best['from']:g} to "
                                    f"{best['to']:g} gives a margin of {best['margin_mm']:+.2f} mm.",
                          "approved": False})
    return proposals


def explain_fixes(fixes: list[dict], rows: list[dict], run: Path | None, project: Project) -> list[dict]:
    """AI first pass: a short explanation per proposed fix, written only from the engine's facts."""
    for fix in fixes:
        row = next((r for r in rows if r["rule"] == fix["rule"] and r["feature"] == fix["feature"]), {})
        facts = [f"Rule: {row.get('label', fix['rule'])} ({fix['requirement']}) at {fix['feature']}.",
                 f"Measured {row.get('value_mm')} mm against a limit of {row.get('limit_mm')} mm."]
        if fix.get("parameter"):
            facts += [f"Proposed change: {fix['parameter']} from {fix['from']} to {fix['to']}.",
                      f"Margin after the change: {fix['margin_after_mm']} mm.",
                      "Other rules failing after the change: " + (", ".join(fix["new_failures"]) or "none") + "."]
        else:
            facts.append("No single editable parameter clears it.")
        fix["explanation"] = draft("Explain to the engineer why this rule fails and what the proposed change does.",
                                   facts, fix.get("reason", ""), module="M11", step="fix_explanation", run=run,
                                   project=project)
    return fixes


def requirement_status(rows: list[dict], flat: dict, spring: list[dict], stock: dict, links: dict) -> list[dict]:
    """Rule lines carry their own requirement. The flat pattern, springback and stock lines use the study's links."""
    lines = []
    for req in sorted({r["requirement"] for r in rows}):
        mine = [r for r in rows if r["requirement"] == req]
        status = ("FAIL" if any(r["status"] == "FAIL" for r in mine) else
                  "NOT_EVALUATED" if any(r["status"] == "NOT_EVALUATED" for r in mine) else "PASS")
        lines.append({"req_id": req, "module": "M11", "status": status,
                      "evidence": f"{len(mine)} rule checks, {sum(r['status'] == 'FAIL' for r in mine)} failed"})
    unfolded = flat["status"] in {"CALCULATED", "RANGE_ONLY"}
    found = {
        "flat_pattern": ("OPEN" if unfolded else "NOT_EVALUATED",
                         "Flat pattern unfolds from one blank; strip layout and press direction need the toolmaker."
                         if unfolded else flat["reason"]),
        "springback": ("OPEN" if spring else "NOT_EVALUATED",
                       f"Overbend {min(s['overbend_deg'] for s in spring):g} to {max(s['overbend_deg'] for s in spring):g} deg "
                       "at minimum yield; tool angle to be set from first articles." if spring else
                       "No bend angles: the template is not described as a sheet."),
        "blank_vs_stock": (stock["status"], stock.get("reason") or f"Blank {stock.get('blank_mm')} mm against stocked sheet."),
    }
    lines += [{"req_id": req, "module": "M11", "status": found[key][0], "evidence": found[key][1]}
              for key, ids in links.items() if key in found for req in ids]
    return lines


def blank_vs_stock(flat: dict, params, shop: dict | None) -> dict:
    if shop is None:
        return {"status": "NOT_EVALUATED", "reason": "No shop capability profile (M0) was given. Pass --shop <file>."}
    if not flat.get("flats"):
        return {"status": "NOT_EVALUATED", "reason": "No flat pattern."}
    sizes = [s for s in shop.get("stocked_sheet_mm", []) if math.isclose(s["thickness"], params.thickness_mm, abs_tol=1e-6)]
    if not sizes:
        return {"status": "FAIL", "reason": f"No stocked sheet in {params.thickness_mm:g} mm."}
    largest = max(max(f["blank_mm"]) for f in flat["flats"].values())
    smallest = min(min(f["blank_mm"]) for f in flat["flats"].values())
    fits = [s for s in sizes if max(s["length"], s["width"]) >= largest and min(s["length"], s["width"]) >= smallest]
    return {"status": "PASS" if fits else "FAIL", "blank_mm": [largest, smallest], "fits": fits}


def check_run(run: Path, *, concept_id: str | None = None, k_factor: float | None = None,
              shop_path: Path | None = None, study_path: Path | None = None, out: Path | None = None,
              project: Project | None = None) -> dict:
    study = yaml.safe_load(study_path.read_text(encoding="utf-8")) if study_path else {}
    if project is None:
        project = load_project(study["project"]) if study.get("project") else load_project()
    if k_factor is None and study.get("k_factor") is not None:
        k_factor = float(study["k_factor"])
    params, features = load_concept(run, concept_id, project)
    out = out or run / "m11_dfm"
    out.mkdir(parents=True, exist_ok=True)
    shop = yaml.safe_load(shop_path.read_text(encoding="utf-8")) if shop_path else None
    rows = rule_rows(params, features, project)
    flat = flat_patterns(params, project, k_factor)
    dxf = []
    for k, pattern in (flat.get("flats") or {}).items():
        dxf.append(write_dxf(pattern, out / f"{params.concept_id}_flat_k{k.replace('.', 'p')}.dxf").name)
    bends = next(iter(flat["flats"].values()))["bends"] if flat.get("flats") else []
    spring = springback(params, bends, project)
    stock = blank_vs_stock(flat, params, shop)
    report = {
        "schema_name": "vaiper.m11_report", "schema_version": "0.1.0", "run": run.name,
        "concept_id": params.concept_id, "template": params.template_name, "thickness_mm": params.thickness_mm,
        "rules": rows,
        "summary": {s: sum(r["status"] == s for r in rows) for s in ("PASS", "FAIL", "NOT_EVALUATED")},
        "tightest": sorted((r for r in rows if r.get("margin_mm") is not None), key=lambda r: r["margin_mm"])[:5],
        "flat_pattern": {k: v for k, v in flat.items() if k != "flats"} | {
            "blank_mm": {k: f["blank_mm"] for k, f in (flat.get("flats") or {}).items()}, "dxf": dxf},
        "springback": spring,
        "blank_vs_stock": stock,
        "fixes": explain_fixes(propose_fixes(params, rows, project), rows, run, project),
        "requirements": requirement_status(rows, flat, spring, stock, study.get("requirements", {})),
        "engineer_gate": {"status": "PENDING", "decision": "Approve or reject each proposed fix."},
    }
    (out / REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def apply_fixes(run: Path, fixes_path: Path, out: Path, *, concept_id: str | None = None,
                project: Project | None = None) -> dict:
    """Rebuild the concept with the approved parameter changes, write the corrected CAD and check it again."""
    project = project or load_project()
    params, _ = load_concept(run, concept_id, project)
    approved = yaml.safe_load(fixes_path.read_text(encoding="utf-8"))
    changes = {item["parameter"]: item["to"] for item in approved.get("approved", [])}
    if not changes:
        raise ValueError(f"{fixes_path} approves no fix.")
    fixed = project.concept({**params.model_dump(), **changes, "concept_id": f"{params.concept_id}_m11"})
    artifact, dfm = generate_concept(fixed, out_dir=out / "m4_concepts", project=project)
    _, features, _ = project.family.builder(fixed.template_name)(fixed)
    rows = rule_rows(fixed, features, project)
    result = {"concept_id": fixed.concept_id, "changes": changes, "approved_by": approved.get("approver"),
              "step": Path(artifact.step_path).name, "dfm_pass": dfm.passed,
              "rules": {s: sum(r["status"] == s for r in rows) for s in ("PASS", "FAIL", "NOT_EVALUATED")}}
    (out / "m11_applied.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
