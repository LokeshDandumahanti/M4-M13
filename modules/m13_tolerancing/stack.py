"""M13: datums and GD&T proposal, Monte Carlo stack-up of hole positions, and the draft drawing for one concept.

The datum scheme, tolerances and special characteristics come from the requirements. Each process spread is taken
from a tolerance at the Cpk the requirements ask for. Bend angle scatter is carried through the bends between datum
B and each hole, so a hole on another flange moves when a bend is off. Nothing here releases the drawing.
"""

from __future__ import annotations

import json
import math
import shutil
from datetime import date
from pathlib import Path

import numpy as np
import yaml

from core.project import Project, load_project
from modules.m11_dfm.check import _concept, load_concept

REPORT = "m13_report.json"


def _value(project: Project, item):
    return project.lookup(item) if isinstance(item, str) and "." in item else item


def _rotate(points: np.ndarray, origin: np.ndarray, axis: np.ndarray, angles: np.ndarray) -> np.ndarray:
    """Rotate points (n, 3) about the line through origin along axis by angles (n,), Rodrigues' formula."""
    k = axis / np.linalg.norm(axis)
    v = points - origin
    c, s = np.cos(angles)[:, None], np.sin(angles)[:, None]
    return origin + v * c + np.cross(k, v) * s + np.outer(1 - np.cos(angles), np.ones(3)) * k * (v @ k)[:, None]


def datum_frame(features, regions, datums) -> dict:
    """Origin at datum B, first axis towards datum C, third axis along the normal of datum A."""
    by_tag = {f.tag: f for f in features}
    b = np.array(by_tag[datums["B"]["feature"]].position_mm)
    c = np.array(by_tag[datums["C"]["feature"]].position_mm)
    a = next(r for r in regions if r["tag"] == datums["A"]["region"])
    n = np.array(a.get("normal") or (0.0, 0.0, 1.0), dtype=float)
    u = (c - b) - np.dot(c - b, n) * n
    u /= np.linalg.norm(u)
    return {"origin": b, "u": u, "v": np.cross(n, u), "n": n, "a_level": float(np.dot(a["centroid_mm"], n))}


def basic_dimensions(features, frame, tags) -> list[dict]:
    by_tag = {f.tag: f for f in features}
    out = []
    for tag in tags:
        p = np.array(by_tag[tag].position_mm) - frame["origin"]
        out.append({"feature": tag, "size_mm": by_tag[tag].size_mm,
                    "from_B_along_BC_mm": round(float(p @ frame["u"]), 3),
                    "from_B_across_mm": round(float(p @ frame["v"]), 3),
                    "below_A_mm": round(frame["a_level"] - float(np.array(by_tag[tag].position_mm) @ frame["n"]), 3)})
    return out


def bends_between(features, start: np.ndarray, target: np.ndarray) -> list:
    """Bends that lie between datum B and a feature, nearest to B first.

    A bend counts when it is nearer to B than the feature is, measured straight. This holds for open chains such as
    L, Z and hat sections, where each flange lies further from B than the bend that carries it.
    """
    bends = [f for f in features if f.kind == "bend"]
    reach = np.linalg.norm(target - start)
    inside = [b for b in bends if np.linalg.norm(np.array(b.position_mm) - start) < reach]
    return sorted(inside, key=lambda b: np.linalg.norm(np.array(b.position_mm) - start))


def hole_position_stack(features, frame, tags, tol: dict, cap: float, samples: int, rng) -> list[dict]:
    """Position of each hole in the datum frame with bend scatter and the hole's own position spread."""
    by_tag = {f.tag: f for f in features}
    sigma_bend = math.radians(tol["bend_angle_deg"]) / cap
    sigma_pos = tol["hole_position_dia_mm"] / 2 / cap
    radius = tol["hole_position_dia_mm"] / 2
    out = []
    for tag in tags:
        nominal = np.array(by_tag[tag].position_mm, dtype=float)
        chain = bends_between(features, frame["origin"], nominal)
        moved = np.tile(nominal, (samples, 1))
        for bend in reversed(chain):  # the bend furthest from B first, so nearer bends carry it
            moved = _rotate(moved, np.array(bend.position_mm), np.array(bend.axis, dtype=float),
                            rng.normal(0.0, sigma_bend, samples))
        d = moved - nominal
        bu, bv = d @ frame["u"], d @ frame["v"]
        own_u, own_v = rng.normal(0, sigma_pos, samples), rng.normal(0, sigma_pos, samples)
        r = np.hypot(bu + own_u, bv + own_v)
        inside = float(np.mean(r <= radius))
        # A hole on the datum flange meets Ø with this share (2D normal spread at the stated capability).
        flat_share = 1 - math.exp(-cap ** 2 / 2)
        needed = None
        if chain and inside < flat_share:
            # The bend part of the error scales with the bend tolerance for small angles; bisect on that scale.
            low, high = 0.0, 1.0
            for _ in range(30):
                mid = (low + high) / 2
                ok = np.mean(np.hypot(mid * bu + own_u, mid * bv + own_v) <= radius) >= flat_share
                low, high = (mid, high) if ok else (low, mid)
            needed = round(tol["bend_angle_deg"] * low, 4)
        out.append({"feature": tag, "bends_between": [b.tag for b in chain],
                    "position_tolerance_dia_mm": tol["hole_position_dia_mm"],
                    "share_within_tolerance": round(inside, 5), "flat_hole_share": round(flat_share, 5),
                    "radial_error_p99_mm": round(float(np.quantile(r, 0.99)), 3),
                    "status": "PASS" if inside >= flat_share - 1e-3 else "FAIL",
                    "bend_tolerance_needed_deg": needed,
                    "height_change_p99_mm": round(float(np.quantile(np.abs(d @ frame["n"]), 0.99)), 3)})
    return out


def coplanarity(features, frame, tag: str, tol: dict, cap: float, feet: int, samples: int, rng) -> dict:
    """Height of the datum A face at a hole on each foot, from bend scatter; the spread over the feet."""
    by_tag = {f.tag: f for f in features}
    nominal = np.array(by_tag[tag].position_mm, dtype=float)
    chain = bends_between(features, frame["origin"], nominal)
    sigma = math.radians(tol["bend_angle_deg"]) / cap
    heights = np.zeros((samples, feet))
    for foot in range(feet):
        moved = np.tile(nominal, (samples, 1))
        for bend in reversed(chain):
            moved = _rotate(moved, np.array(bend.position_mm), np.array(bend.axis, dtype=float), rng.normal(0, sigma, samples))
        heights[:, foot] = (moved - nominal) @ frame["n"]
    spread = heights.max(axis=1) - heights.min(axis=1)
    limit = tol["coplanarity_mm"]
    share = float(np.mean(spread <= limit))
    return {"feet": feet, "limit_mm": limit, "share_within": round(share, 5), "spread_p99_mm": round(float(np.quantile(spread, 0.99)), 3),
            "status": "PASS" if share >= 0.9973 else "FAIL",
            "basis": "bend scatter only; floor pan and thickness variation not included"}


def floor_fastener_fit(spec: dict, tol: dict, cap: float, samples: int, rng) -> dict:
    """Fixed-fastener stack: the bolt must pass the foot's clearance hole while it threads into the floor nut.

    The mating nut's position tolerance is not given, so it is set to what the fixed-fastener formula leaves:
    T_floor = H_min - F_max - T_foot. The result shows whether the foot's tolerance leaves the mating part any room.
    """
    h_min, h_max = spec["hole_dia_mm"]
    f_min, f_max = spec["bolt_dia_mm"]
    t_foot = tol["hole_position_dia_mm"]
    t_floor = round(h_min - f_max - t_foot, 3)
    if t_floor <= 0:
        return {"status": "FAIL", "floor_budget_dia_mm": t_floor,
                "reason": "The foot's position tolerance uses the whole clearance; the floor nut has none left."}
    foot = rng.normal(0, t_foot / 2 / cap, (samples, 2))
    floor = rng.normal(0, t_floor / 2 / cap, (samples, 2))
    hole, bolt = rng.uniform(h_min, h_max, samples), rng.uniform(f_min, f_max, samples)
    fits = np.linalg.norm(foot - floor, axis=1) <= (hole - bolt) / 2
    return {"status": "PASS" if fits.mean() >= 0.9999 else "FAIL", "share_assembling": round(float(fits.mean()), 6),
            "worst_case_ok": bool(t_foot + t_floor <= h_min - f_max + 1e-9),
            "floor_budget_dia_mm": t_floor, "hole_dia_mm": [h_min, h_max], "bolt_dia_mm": [f_min, f_max],
            "note": f"Mating nut position Ø{t_floor:g} mm is derived, not given. {spec.get('budget_note', '')}".strip()}


def gdt(frame_tags: dict, positioned: list[str], tol: dict, sources: dict) -> list[dict]:
    a, b, c = frame_tags["A"]["region"], frame_tags["B"]["feature"], frame_tags["C"]["feature"]
    rows = [{"feature": a, "control": "flatness", "tolerance": f"{tol['datum_a_flatness_mm']:g}", "datums": "",
             "source": sources["tolerances"]},
            {"feature": b, "control": "datum B", "tolerance": "", "datums": "", "source": sources["datums"]},
            {"feature": c, "control": "datum C", "tolerance": "", "datums": "", "source": sources["datums"]}]
    rows += [{"feature": h, "control": "position", "tolerance": f"Ø{tol['hole_position_dia_mm']:g}", "datums": "A|B|C",
              "source": sources["tolerances"]} for h in positioned]
    if "weld_nut_perp_deg" in tol:
        rows.append({"feature": "weld nut axis", "control": "perpendicularity", "tolerance": f"{tol['weld_nut_perp_deg']:g}°",
                     "datums": "A", "source": sources["tolerances"]})
    rows.append({"feature": "all untoleranced", "control": "general", "tolerance": tol["general"], "datums": "",
                 "source": sources["datums"]})
    return rows


def drawing(step: Path, cid: str, params, project: Project, dims: list[dict], frames: list[dict], sc: list[dict],
            drawing_notes: list[str], out: Path) -> tuple[Path, Path]:
    """Three orthographic views and an isometric view of the STEP solid, with the GD&T table, notes and title block."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from build123d import ExportDXF, Unit, import_step

    solid = import_step(str(step))
    bb = solid.bounding_box()
    centre = ((bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2)
    views = {"Top": ((0, 0, 1), (0, 1, 0)), "Front": ((0, -1, 0), (0, 0, 1)),
             "Right": ((1, 0, 0), (0, 0, 1)), "Isometric": ((1, -1, 1), (0, 0, 1))}
    projected = {}
    for name, (look, up) in views.items():
        origin = tuple(c + 500 * l for c, l in zip(centre, look))
        visible, hidden = solid.project_to_viewport(origin, up, centre)
        projected[name] = (visible, hidden)

    def polylines(edges):
        for e in edges:
            pts = [e.position_at(t) for t in np.linspace(0, 1, 24 if e.geom_type != "LINE" else 2)]
            yield [p.X for p in pts], [p.Y for p in pts]

    fig = plt.figure(figsize=(16.54, 11.69))  # A3 landscape
    slots = {"Top": [0.04, 0.52, 0.30, 0.40], "Front": [0.04, 0.10, 0.30, 0.40],
             "Right": [0.36, 0.10, 0.22, 0.40], "Isometric": [0.36, 0.52, 0.22, 0.40]}
    for name, rect in slots.items():
        ax = fig.add_axes(rect)
        visible, hidden = projected[name]
        for xs, ys in polylines(hidden):
            ax.plot(xs, ys, color="#8A8F99", lw=0.5, ls=(0, (3, 2)))
        for xs, ys in polylines(visible):
            ax.plot(xs, ys, color="#111111", lw=0.9)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(name, fontsize=10, loc="left")

    def table(rect, title, header, rows, size=7.5):
        ax = fig.add_axes(rect)
        ax.axis("off")
        ax.set_title(title, fontsize=10, loc="left")
        if rows:
            t = ax.table(cellText=rows, colLabels=header, loc="upper left", cellLoc="left", colLoc="left")
            t.auto_set_font_size(False)
            t.set_fontsize(size)
            t.scale(1, 1.25)

    table([0.60, 0.70, 0.38, 0.24], "Geometric tolerances (proposed)", ["Feature", "Control", "Tol.", "Datums", "Source"],
          [[f["feature"], f["control"], f["tolerance"], f["datums"], f["source"]] for f in frames])
    table([0.60, 0.48, 0.38, 0.18], "Basic dimensions from datum B (mm)", ["Feature", "Size", "Along B→C", "Across", "Below A"],
          [[d["feature"], f"Ø{d['size_mm']:g}", f"{d['from_B_along_BC_mm']:g}", f"{d['from_B_across_mm']:g}",
            f"{d['below_A_mm']:g}"] for d in dims])
    material = project.material
    values = {"material": material.get("grade_family", ""), "thickness": f"{params.thickness_mm:g}"}
    notes = [f"{i}. {text.format(**values)}" for i, text in enumerate(drawing_notes, start=1)]
    if sc:
        notes += [f"{len(notes) + 1}. Special characteristics:"] + [f"   {s['category']}: {s['item']}" for s in sc]
    ax = fig.add_axes([0.60, 0.16, 0.38, 0.30])
    ax.axis("off")
    ax.set_title("Notes", fontsize=10, loc="left")
    ax.text(0, 1, "\n".join(notes), va="top", fontsize=7.8, family="sans-serif")
    ax = fig.add_axes([0.60, 0.02, 0.38, 0.12])
    ax.axis("off")
    ax.add_patch(plt.Rectangle((0, 0), 1, 1, fill=False, lw=1.0, transform=ax.transAxes))
    ax.text(0.02, 0.78, f"{cid}   ·   {project.spec.id}", fontsize=10, weight="bold", transform=ax.transAxes)
    ax.text(0.02, 0.50, f"Units mm  ·  Third-angle projection  ·  General tolerances per frame table  ·  {date.today().isoformat()}",
            fontsize=8, transform=ax.transAxes)
    ax.text(0.02, 0.22, "DRAFT from M13. Not released: engineer review and approval pending.", fontsize=8.5,
            color="#9A1B1B", transform=ax.transAxes)
    pdf = out / f"{cid}_drawing.pdf"
    fig.savefig(pdf)
    fig.savefig(out / f"{cid}_drawing_preview.png", dpi=100)
    plt.close(fig)

    dxf = ExportDXF(unit=Unit.MM)
    dxf.add_layer("VISIBLE")
    dxf.add_layer("HIDDEN", line_type=ExportDXF.LineType.HIDDEN if hasattr(ExportDXF, "LineType") else None)
    from build123d import Location
    shift = 0.0
    for name in ("Top", "Front", "Right"):
        visible, hidden = projected[name]
        for e in visible:
            dxf.add_shape(Location((shift, 0, 0)) * e, layer="VISIBLE")
        for e in hidden:
            dxf.add_shape(Location((shift, 0, 0)) * e, layer="HIDDEN")
        shift += 160.0
    path = out / f"{cid}_drawing.dxf"
    dxf.write(path)
    return pdf, path


def run(run_dir: Path, spec_path: Path, *, concept_id: str | None = None, project: Project | None = None,
        out: Path | None = None, with_drawing: bool = True) -> dict:
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    project = project or load_project(spec["project"])
    params, features = load_concept(run_dir, concept_id, project)
    cid = _concept(run_dir, concept_id)
    out = out or run_dir / "m13_tolerancing"
    out.mkdir(parents=True, exist_ok=True)
    meta = json.loads((run_dir / "m4_concepts" / f"{cid}_metadata.json").read_text(encoding="utf-8"))
    tol = {k: _value(project, v) for k, v in spec["tolerances"].items()}
    cap = float(spec["capability"]["sigmas_per_half_tolerance"])
    rng = np.random.default_rng(spec["seed"])
    frame = datum_frame(features, meta["tagged_regions"], spec["datums"])
    tags = [spec["datums"]["C"]["feature"], *spec["positioned_holes"]]
    dims = basic_dimensions(features, frame, tags)
    positions = hole_position_stack(features, frame, spec["positioned_holes"], tol, cap, spec["samples"], rng)
    far_hole = next((p["feature"] for p in positions if p["bends_between"]), None)
    coplanar = (coplanarity(features, frame, far_hole, tol, cap, spec["feet"], spec["samples"], rng)
                if far_hole and spec.get("feet") else None)
    fit = floor_fastener_fit(spec["floor_fastener"], tol, cap, spec["samples"], rng)
    frames = gdt(spec["datums"], spec["positioned_holes"], tol, spec["sources"])
    sc = project.lookup(spec["special_characteristics"]) if spec.get("special_characteristics") else []
    step = run_dir / "m4_concepts" / f"{cid}.step"
    shutil.copyfile(step, out / step.name)
    files = {"step": step.name}
    if with_drawing:
        pdf, dxf = drawing(step, cid, params, project, dims, frames, sc, spec.get("drawing_notes", []), out)
        files.update({"drawing_pdf": pdf.name, "drawing_dxf": dxf.name})

    worst_pos = "FAIL" if any(p["status"] == "FAIL" for p in positions) else "PASS"
    found = {
        "datum_scheme": ("DRAFTED", "Datums A, B, C and general tolerance on the draft drawing."),
        "hole_position": (worst_pos, "; ".join(
            f"{p['feature']}: {100 * p['share_within_tolerance']:.1f}% within Ø{p['position_tolerance_dia_mm']:g}"
            + (f" (bends {', '.join(p['bends_between'])})" if p["bends_between"] else "") for p in positions)),
        "fastener_fit": (fit["status"], f"Bolt assembles in {100 * fit.get('share_assembling', 0):.3f}% of samples; "
                                        f"{fit.get('note') or fit.get('reason')}"),
        "special_characteristics": ("DRAFTED", f"{len(sc)} special characteristics in the drawing notes."),
        "model_definition": ("OPEN", "STEP is written without product manufacturing information (PMI)."),
    }
    if coplanar:
        found["coplanarity"] = (coplanar["status"], f"Datum A height spread over {coplanar['feet']} feet within "
                                f"{coplanar['limit_mm']:g} mm in {100 * coplanar['share_within']:.2f}% of samples ({coplanar['basis']}).")
    requirements = [{"req_id": req, "module": "M13", "status": found[key][0], "evidence": found[key][1]}
                    for key, ids in spec.get("requirements", {}).items() if key in found for req in ids]
    report = {
        "schema_name": "vaiper.m13_report", "schema_version": "0.1.0", "run": run_dir.name, "concept_id": cid,
        "tolerancing_file": str(spec_path).replace("\\", "/"),
        "datum_frame": {k: (v.round(4).tolist() if isinstance(v, np.ndarray) else v) for k, v in frame.items()},
        "gdt": frames, "basic_dimensions": dims, "hole_positions": positions, "coplanarity": coplanar,
        "floor_fastener": fit, "files": files, "requirements": requirements,
        "method": {"capability": f"tolerance band = ±{cap:g} standard deviations ({spec['capability'].get('source', '')})",
                   "samples": spec["samples"], "seed": spec["seed"]},
        "engineer_gate": {"status": "PENDING", "decision": "Release the drawing."},
    }
    operations=spec.get('post_forming_holes',[])
    if not operations and (run_dir/'downstream_settings.json').is_file():
        settings=json.loads((run_dir/'downstream_settings.json').read_text(encoding='utf-8'))
        operations=settings.get('drawing',{}).get('bend_model',{}).get('post_forming_holes',[])
    if operations:
        from modules.downstream.post_forming import PostFormingHole, evaluate
        proposals=[]
        for index,item in enumerate(operations):
            operation=PostFormingHole.model_validate(item)
            if operation.tag not in spec['positioned_holes']:
                raise ValueError('Post-forming proposal must identify a positioned hole.')
            proposal=evaluate(operation,tol['hole_position_dia_mm'],spec['samples'],spec['seed']+index,
                              1-math.exp(-cap**2/2))
            proposal['predicted_status']=proposal['status'];proposal['status']='PROPOSED'
            proposal['baseline']=next(p for p in positions if p['feature']==operation.tag)
            proposals.append(proposal)
        report['post_forming_holes']=proposals
        report['post_forming_status']='PROPOSED_UNVALIDATED_PROCESS'
    (out / REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
