"""M10: design of experiments, surrogate with an error estimate, robust optimum and trade-off set for one concept.

Every point is built by M4 and screened by M5's coarse C3D10 model, so the gates, values and limits are the ones M5
reports for the project. The optimum is checked again with M4 and M5 before it is reported. Confirming it with the
full CalculiX cases is a separate step (``confirm``), because solves need approval.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import yaml
from scipy.stats import norm, qmc

from core.project import Project, load_project
from modules.m4_concepts.dfm_check import run_rules
from modules.m4_concepts.templates import generate_concept
from modules.m5_screening.screener import screen_concepts

REPORT = "m10_report.json"
LOWER_IS_BETTER = {"<", "<="}
MASS_UNITS = {"g", "kg"}
SIGMAS = 2.0  # predicted value plus or minus two standard deviations of the surrogate


def read_study(path: Path) -> dict:
    study = yaml.safe_load(path.read_text(encoding="utf-8"))
    if study.get("objective") != "lowest_mass":
        raise ValueError("Only the lowest_mass objective is supported until the M3 cost model exists.")
    if "thickness_mm" not in study["variables"]:
        raise ValueError("The study needs thickness_mm as a variable to check robustness to thickness scatter.")
    return study


def design_points(study: dict, n: int | None = None, seed: int | None = None) -> list[dict[str, float]]:
    """Latin hypercube over the study variables."""
    names = list(study["variables"])
    low = np.array([study["variables"][k]["low"] for k in names], dtype=float)
    high = np.array([study["variables"][k]["high"] for k in names], dtype=float)
    unit = qmc.LatinHypercube(d=len(names), seed=study["seed"] if seed is None else seed).random(n or study["points"])
    return [{k: round(float(v), 3) for k, v in zip(names, low + row * (high - low))} for row in unit]


def evaluate(project: Project, study: dict, values: dict[str, float], name: str, out_dir: Path) -> dict:
    """Build one variant with M4 and screen it with M5. A variant that cannot be built is kept with its reason."""
    base = {item.concept_id: item for item in project.concepts()}[study["base_concept"]]
    record: dict = {"name": name, "values": values}
    try:
        params = project.concept({**base.model_dump(), **values, "concept_id": name})
        artifact, dfm = generate_concept(params, out_dir=out_dir / "m4", project=project)
        score = screen_concepts([(artifact, dfm)], out_dir=out_dir / "m5" / name, project=project).scores[0]
    except Exception as error:  # an invalid shape is a result of the study, not a crash
        return {**record, "built": False, "error": f"{type(error).__name__}: {error}"}
    gates = {item.name: {"value": item.value, "operator": item.operator, "limit": item.limit, "unit": item.unit,
                         "status": item.status} for item in score.gate_checks}
    return {**record, "built": True, "mass_g": artifact.mass_g, "dfm_pass": dfm.passed,
            "dfm_violations": list(dfm.violations), "gate_status": score.gate_status, "gates": gates}


def _numeric_gates(points: list[dict]) -> dict[str, dict]:
    """Gates with a value and a limit, described by the first point that has them."""
    found: dict[str, dict] = {}
    for point in points:
        for gate, item in point.get("gates", {}).items():
            if item["value"] is not None and item["limit"] is not None and gate not in found:
                found[gate] = {k: item[k] for k in ("operator", "limit", "unit")}
    return found


class Surrogate:
    """One Gaussian process per gate on variables scaled to the study box, with a cross-validated error estimate."""

    def __init__(self, study: dict, points: list[dict]):
        from sklearn.gaussian_process import GaussianProcessRegressor
        from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
        from sklearn.model_selection import KFold

        self.names = list(study["variables"])
        self.low = np.array([study["variables"][k]["low"] for k in self.names], dtype=float)
        self.high = np.array([study["variables"][k]["high"] for k in self.names], dtype=float)
        self.gates = _numeric_gates(points)
        usable = [p for p in points if p.get("built")]
        if len(usable) < 2 * len(self.names) + 2:
            raise ValueError(f"Only {len(usable)} points were built. The surrogate needs at least {2 * len(self.names) + 2}.")
        x = self.scale(np.array([[p["values"][k] for k in self.names] for p in usable]))

        def model():
            kernel = (ConstantKernel(1.0, (1e-3, 1e3)) * Matern(np.ones(len(self.names)), (1e-2, 1e2), nu=2.5)
                      + WhiteKernel(1e-4, (1e-8, 1e-1)))
            return GaussianProcessRegressor(kernel, normalize_y=True, n_restarts_optimizer=3, random_state=0)

        self.models, self.errors = {}, {}
        folds = KFold(n_splits=min(5, len(usable)), shuffle=True, random_state=0)
        for gate in self.gates:
            rows = [i for i, p in enumerate(usable) if p["gates"].get(gate, {}).get("value") is not None]
            xs, ys = x[rows], np.array([usable[i]["gates"][gate]["value"] for i in rows], dtype=float)
            residuals, inside = [], 0
            for train, test in folds.split(xs):
                fitted = model().fit(xs[train], ys[train])
                mean, sd = fitted.predict(xs[test], return_std=True)
                residuals.extend(mean - ys[test])
                inside += int(np.sum(np.abs(mean - ys[test]) <= 1.96 * sd))
            residuals = np.array(residuals)
            span = float(np.ptp(ys)) or 1.0
            self.errors[gate] = {
                "points": len(rows),
                "rmse": float(np.sqrt(np.mean(residuals ** 2))),
                "max_abs_error": float(np.max(np.abs(residuals))),
                "rmse_percent_of_range": 100.0 * float(np.sqrt(np.mean(residuals ** 2))) / span,
                "r2": float(1.0 - np.sum(residuals ** 2) / max(np.sum((ys - ys.mean()) ** 2), 1e-12)),
                "share_inside_95_interval": inside / len(rows),
                "unit": self.gates[gate]["unit"],
                "method": f"{folds.get_n_splits()}-fold cross-validation",
            }
            self.models[gate] = model().fit(xs, ys)

    def scale(self, x: np.ndarray) -> np.ndarray:
        return (x - self.low) / (self.high - self.low)

    def predict(self, gate: str, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return self.models[gate].predict(self.scale(np.atleast_2d(x)), return_std=True)


def _worst_case(surrogate: Surrogate, study: dict, x: np.ndarray) -> dict[str, dict[str, np.ndarray]]:
    """Each gate at the side of the thickness tolerance that is worse for it, plus or minus two sigma.

    Stiffness, frequency and stress are worst in the thinnest sheet. Mass is worst in the thickest. The pack stops at
    the specified maximum thickness, so mass at the upper tolerance is scaled with thickness from the nominal value.
    """
    tol = float(study["robustness"]["thickness_tolerance_mm"])
    t_col = surrogate.names.index("thickness_mm")
    thin = x.copy()
    thin[:, t_col] -= tol
    out = {}
    for gate, info in surrogate.gates.items():
        if info["unit"] in MASS_UNITS:
            mean, sd = surrogate.predict(gate, x)
            factor = (x[:, t_col] + tol) / x[:, t_col]
            out[gate] = {"value": (mean + SIGMAS * sd) * factor, "basis": "nominal mass scaled to the thickest sheet"}
        else:
            mean, sd = surrogate.predict(gate, thin)
            bound = mean + SIGMAS * sd if info["operator"] in LOWER_IS_BETTER else mean - SIGMAS * sd
            out[gate] = {"value": bound, "basis": "thinnest sheet"}
    return out


def _passes(value: np.ndarray, operator: str, limit: float) -> np.ndarray:
    return {"<": value < limit, "<=": value <= limit, ">": value > limit, ">=": value >= limit}[operator]


def _margin(value: float, operator: str, limit: float) -> float:
    """Signed margin as a fraction of the limit; positive means the gate passes."""
    return (limit - value) / abs(limit) if operator in LOWER_IS_BETTER else (value - limit) / abs(limit)


def search(surrogate: Surrogate, study: dict, candidates: int = 20000) -> list[dict]:
    """Candidates whose worst-case predictions pass every gate, lightest first."""
    tol = float(study["robustness"]["thickness_tolerance_mm"])
    low, high = surrogate.low.copy(), surrogate.high.copy()
    t_col = surrogate.names.index("thickness_mm")
    low[t_col] = max(low[t_col], surrogate.low[t_col] + tol)  # keep the thinnest sheet inside the trained data
    unit = qmc.LatinHypercube(d=len(low), seed=study["seed"] + 1).random(candidates)
    x = low + unit * (high - low)
    worst = _worst_case(surrogate, study, x)
    ok = np.ones(len(x), dtype=bool)
    for gate, info in surrogate.gates.items():
        ok &= _passes(worst[gate]["value"], info["operator"], info["limit"])
    mass_gate = next(g for g, info in surrogate.gates.items() if info["unit"] in MASS_UNITS)
    nominal_mass, _ = surrogate.predict(mass_gate, x)
    order = [int(i) for i in np.argsort(nominal_mass) if ok[i]]
    return [{"values": {k: round(float(v), 2) for k, v in zip(surrogate.names, x[i])},
             "predicted_mass_g": float(nominal_mass[i]),
             "worst_case": {g: float(worst[g]["value"][i]) for g in surrogate.gates}} for i in order]


def snap_to_gauges(candidates: list[dict], gauges: list[float] | None) -> list[dict]:
    """Move each candidate up to the nearest stocked sheet gauge, then sort again by predicted mass.

    A thicker sheet only adds stiffness, strength and frequency, so rounding up keeps a passing candidate passing; mass
    is scaled with thickness. Candidates thicker than every stocked gauge are dropped. Without gauges the list is
    unchanged.
    """
    if not gauges:
        return candidates
    stocked, out, seen = sorted(float(g) for g in gauges), [], set()
    for candidate in candidates:
        t = candidate["values"]["thickness_mm"]
        gauge = next((g for g in stocked if g >= t - 1e-9), None)
        if gauge is None:
            continue
        values = {**candidate["values"], "thickness_mm": gauge}
        key = tuple(sorted(values.items()))
        if key in seen:
            continue
        seen.add(key)
        out.append({**candidate, "values": values, "predicted_mass_g": candidate["predicted_mass_g"] * gauge / t,
                    "snapped_from_mm": t})
    return sorted(out, key=lambda c: c["predicted_mass_g"])


def forming_rules_pass(project: Project, study: dict, values: dict[str, float]) -> bool:
    """M4's forming rules at nominal and thinnest sheet. Geometry only, so it is exact and takes under a second."""
    base = {item.concept_id: item for item in project.concepts()}[study["base_concept"]]
    tol = float(study["robustness"]["thickness_tolerance_mm"])
    for thickness in (values["thickness_mm"], values["thickness_mm"] - tol):
        try:
            params = project.concept({**base.model_dump(), **values, "thickness_mm": round(thickness, 3),
                                      "concept_id": "m10_rule_check"})
            _, features, _ = project.family.builder(params.template_name)(params)
        except Exception:
            return False
        if any(rule.status == "FAIL" for rule in run_rules(params, features, project)):
            return False
    return True


def check_candidate(project: Project, study: dict, candidate: dict, name: str, out_dir: Path) -> dict:
    """Build and screen the candidate at nominal and at the thinnest sheet. Mass at the thickest sheet is scaled."""
    tol = float(study["robustness"]["thickness_tolerance_mm"])
    nominal = evaluate(project, study, candidate["values"], name, out_dir)
    thin_values = {**candidate["values"], "thickness_mm": round(candidate["values"]["thickness_mm"] - tol, 3)}
    thin = evaluate(project, study, thin_values, f"{name}_thin", out_dir)
    result = {"name": name, "values": candidate["values"], "nominal": nominal, "thinnest_sheet": thin, "checks": []}
    if not (nominal.get("built") and thin.get("built")):
        result["passed"] = False
        return result
    t = candidate["values"]["thickness_mm"]
    passed = nominal["dfm_pass"] and thin["dfm_pass"]
    for gate, item in nominal["gates"].items():
        if item["value"] is None or item["limit"] is None:
            continue
        if item["unit"] in MASS_UNITS:
            value, basis = item["value"] * (t + tol) / t, f"nominal mass scaled to {t + tol:g} mm"
        else:
            value, basis = thin["gates"][gate]["value"], f"screened at {t - tol:g} mm"
        ok = bool(_passes(np.array(value), item["operator"], item["limit"]))
        passed &= ok
        result["checks"].append({"gate": gate, "value": value, "operator": item["operator"], "limit": item["limit"],
                                 "unit": item["unit"], "basis": basis, "status": "PASS" if ok else "FAIL",
                                 "margin": _margin(value, item["operator"], item["limit"])})
    result["passed"] = bool(passed)
    return result


def yield_check(study: dict, checked: dict) -> dict:
    """Stress against yield scatter, or against the specified minimum yield when no scatter is supplied."""
    stress = next((c for c in checked["checks"] if c["unit"] == "MPa"), None)
    if stress is None:
        return {"status": "NOT_EVALUATED", "reason": "No stress gate in the screen."}
    scatter = study["robustness"].get("yield_MPa")
    if not scatter:
        return {"status": stress["status"], "stress_MPa": stress["value"], "yield_MPa": stress["limit"],
                "basis": "Specified minimum yield, the worst case. No yield scatter was supplied."}
    rng = np.random.default_rng(study["seed"])
    yields = rng.normal(scatter["mean"], scatter["sd"], int(study["robustness"]["samples"]))
    return {"status": "EVALUATED", "stress_MPa": stress["value"], "basis": "yield scatter supplied in the study",
            "probability_below_yield": float(np.mean(stress["value"] < yields)),
            "analytic_probability": float(norm.cdf((scatter["mean"] - stress["value"]) / scatter["sd"]))}


def tradeoff(points: list[dict], checked: list[dict]) -> list[dict]:
    """Mass against the smallest gate margin, for every built point. The trade-off set is the non-dominated feasible points."""
    rows = []
    for p in points + [c["nominal"] for c in checked]:
        if not p.get("built"):
            continue
        margins = [_margin(g["value"], g["operator"], g["limit"]) for name, g in p["gates"].items()
                   if g["value"] is not None and g["limit"] is not None and g["unit"] not in MASS_UNITS]
        feasible = p["dfm_pass"] and all(g["status"] == "PASS" for g in p["gates"].values() if g["status"] != "NOT_EVALUATED")
        rows.append({"name": p["name"], "mass_g": p["mass_g"], "smallest_margin": min(margins) if margins else None,
                     "feasible_at_nominal": bool(feasible), "values": p["values"]})
    feasible = sorted((r for r in rows if r["feasible_at_nominal"] and r["smallest_margin"] is not None),
                      key=lambda r: (r["mass_g"], -r["smallest_margin"]))
    best = -math.inf
    for row in feasible:
        if row["smallest_margin"] > best:
            row["in_tradeoff_set"], best = True, row["smallest_margin"]
    return rows


def plot(rows: list[dict], optimum: dict | None, path: Path) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(7.5, 4.6), dpi=150)
    other = [r for r in rows if not r["feasible_at_nominal"] and r["smallest_margin"] is not None]
    ok = [r for r in rows if r["feasible_at_nominal"] and r["smallest_margin"] is not None]
    front = sorted((r for r in ok if r.get("in_tradeoff_set")), key=lambda r: r["mass_g"])
    ax.scatter([r["mass_g"] for r in other], [100 * r["smallest_margin"] for r in other], s=18, c="#B8BEC8",
               label="Fails a gate at nominal")
    ax.scatter([r["mass_g"] for r in ok], [100 * r["smallest_margin"] for r in ok], s=22, c="#4A78C2",
               label="Passes every gate at nominal")
    if front:
        ax.plot([r["mass_g"] for r in front], [100 * r["smallest_margin"] for r in front], c="#1F3F7A", lw=1.4,
                label="Trade-off set")
    if optimum:
        ax.scatter([optimum["mass_g"]], [100 * optimum["smallest_margin"]], marker="*", s=180, c="#D9822B",
                   zorder=5, label="Robust optimum")
    ax.axhline(0, c="#7A1F1F", lw=0.8)
    ax.set_xlabel("CAD mass at nominal thickness (g)")
    ax.set_ylabel("Smallest gate margin at nominal (% of limit)")
    ax.legend(fontsize=8, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    return path


def run_study(study_path: Path, out: Path, *, project: Project | None = None, verify: int = 5,
              base_concept: str | None = None) -> dict:
    """Run the design of experiments, fit the surrogate, search, check the best candidates and write the report."""
    study = read_study(study_path)
    if base_concept:
        study["base_concept"] = base_concept
    project = project or load_project(study["project"])
    out.mkdir(parents=True, exist_ok=True)
    points = []
    for i, values in enumerate(design_points(study)):
        point = evaluate(project, study, values, f"{study['base_concept']}_m10_{i:02d}", out / "doe")
        points.append(point)
        status = point.get("gate_status") if point.get("built") else f"not built ({point['error'][:60]})"
        print(f"[M10] DOE {i + 1:2d}/{study['points']}: {values} -> {status}", flush=True)
    (out / "doe.json").write_text(json.dumps(points, indent=2), encoding="utf-8")

    surrogate = Surrogate(study, points)
    candidates = snap_to_gauges(search(surrogate, study), study.get("stock_gauges_mm"))
    # The forming rules are exact geometry checks, so they filter the list before anything is screened again.
    passing, rule_failures = [], 0
    for candidate in candidates:
        if forming_rules_pass(project, study, candidate["values"]):
            passing.append(candidate)
            if len(passing) == verify:
                break
        else:
            rule_failures += 1
    checked, optimum = [], None
    for k, candidate in enumerate(passing):
        result = check_candidate(project, study, candidate, f"{study['base_concept']}_m10_opt{k}", out / "check")
        result["predicted"] = candidate
        checked.append(result)
        print(f"[M10] candidate {k}: {candidate['values']} -> {'PASS' if result['passed'] else 'FAIL'}", flush=True)
        if result["passed"]:
            optimum = result
            break

    rows = tradeoff(points, checked)
    opt_row = next((r for r in rows if optimum and r["name"] == optimum["name"]), None)
    chart = plot(rows, opt_row, out / "tradeoff.png")
    report = {
        "schema_name": "vaiper.m10_report", "schema_version": "0.1.0",
        "project": study["project"], "base_concept": study["base_concept"], "objective": study["objective"],
        "study_file": str(study_path).replace("\\", "/"), "variables": study["variables"],
        "robustness": study["robustness"],
        "doe": {"points": len(points), "built": sum(p.get("built", False) for p in points),
                "file": "doe.json", "method": "Latin hypercube; each point built by M4 and screened by M5 (coarse C3D10)"},
        "surrogate": {"kind": "Gaussian process per gate (Matern 5/2 plus noise)", "error_estimate": surrogate.errors},
        "search": {"candidates_meeting_worst_case": len(candidates),
                   "stock_gauges_mm": study.get("stock_gauges_mm"),
                   "gauge_note": (None if study.get("stock_gauges_mm") else
                                  "No stocked gauges given, so the thickness is continuous. Round up to a stocked gauge "
                                  "and confirm at that thickness."),
                   "lighter_candidates_failing_forming_rules": rule_failures,
                   "rule": f"every gate passes at the worse side of ±{study['robustness']['thickness_tolerance_mm']} mm, "
                           f"predicted value moved {SIGMAS:g} standard deviations towards the limit"},
        "checked_candidates": checked,
        "optimum": None if optimum is None else {
            "name": optimum["name"], "values": optimum["values"], "mass_g": optimum["nominal"]["mass_g"],
            "predicted_mass_g": optimum["predicted"]["predicted_mass_g"], "checks": optimum["checks"],
            "yield": yield_check(study, optimum)},
        "tradeoff": {"chart": chart.name, "rows": rows},
        "requirements": requirement_status(study, optimum),
        "confirmation": {"status": "PENDING", "reason": "Full CalculiX cases need approval. Run `python -m modules.m10_optimisation confirm`."},
        "engineer_gate": {"status": "PENDING", "decision": "Pick from the trade-off set."},
    }
    (out / REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def requirement_status(study: dict, optimum: dict | None) -> list[dict]:
    """One line per requirement the screen covers. A screened pass stays a screening result until confirmed."""
    links = study.get("requirements", {})
    rows = []
    for gate, req_ids in links.items():
        if optimum is None:
            status, evidence = "NOT_EVALUATED", "No candidate passed the robust check."
        elif gate == "DFM":
            ok = optimum["nominal"]["dfm_pass"] and optimum["thinnest_sheet"]["dfm_pass"]
            status, evidence = ("PASS" if ok else "FAIL"), "M4 DFM rules at nominal and thinnest sheet"
        else:
            check = next((c for c in optimum["checks"] if c["gate"] == gate), None)
            if check is None:
                status, evidence = "NOT_EVALUATED", f"M5 reported no value for {gate}."
            else:
                status = "SCREENED_PASS" if check["status"] == "PASS" else "FAIL"
                evidence = f"{gate} {check['value']:.4g} {check['unit']} {check['operator']} {check['limit']:g} ({check['basis']})"
        rows.extend({"req_id": req, "module": "M10", "status": status, "evidence": evidence} for req in req_ids)
    return rows


STATUS_ORDER = ["NOT_CONFIRMED", "INCOMPLETE", "CONFIRMED"]


def confirmation_thickness(report: dict, thickness: str | float) -> tuple[str, float]:
    """Label and sheet thickness for a confirmation: the optimum's nominal sheet, its thinnest sheet, or a value."""
    nominal = float(report["optimum"]["values"]["thickness_mm"])
    if thickness == "nominal":
        return "nominal", nominal
    if thickness == "thinnest":
        return "thinnest", round(nominal - float(report["robustness"]["thickness_tolerance_mm"]), 3)
    value = float(thickness)
    return f"{value:g} mm", value


def combined_status(statuses: list[str]) -> str:
    """The worst of the confirmation statuses; a failed case anywhere means not confirmed."""
    return min(statuses, key=STATUS_ORDER.index) if statuses else "PENDING"


def _solve(run_dir: Path, dvp_id: str, low_memory: bool) -> dict:
    """One case. With ``low_memory`` static decks use CalculiX's iterative solver instead of PARDISO, which ran out of
    memory on a 16 GB laptop and returned all-zero results; other decks keep the default solver."""
    from modules.m7_dvp.evidence import solve_and_record

    if low_memory:
        try:
            return solve_and_record(run_dir, dvp_id, allow_exploratory=True, timeout_s=3600,
                                    static_solver="ITERATIVE CHOLESKY")
        except ValueError as error:
            if "*STATIC" not in str(error):
                raise
        return solve_and_record(run_dir, dvp_id, allow_exploratory=True, timeout_s=3600)
    return solve_and_record(run_dir, dvp_id, allow_exploratory=True, timeout_s=3600, fast=True)


def confirm(study_out: Path, run_dir: Path, *, resume: bool = False, cases: list[str] | None = None,
            thickness: str | float = "nominal", low_memory: bool = False) -> dict:
    """Confirm the optimum with M4 to M8 and the CalculiX cases, then read the results with M9. Solves need approval.

    ``thickness`` is "nominal", "thinnest" (nominal minus the study's tolerance, where the robust search judged
    stiffness, stress and frequency) or a value in mm. Each thickness keeps its own entry, and the overall status is
    the worst of them; it stays INCOMPLETE until the thinnest sheet is confirmed. With ``resume`` the existing run is
    kept and only cases without a completed solve are run again, for example after one ran out of memory. ``cases``
    limits the solves to those activity IDs.
    """
    from modules.m7_dvp.evidence import read_plan
    from modules.m9_results.assess import assess_run
    from orchestrator import run_m4_to_m8_pipeline

    report = json.loads((study_out / REPORT).read_text(encoding="utf-8"))
    if not report.get("optimum"):
        raise ValueError("The study found no optimum to confirm.")
    label, t = confirmation_thickness(report, thickness)
    if not resume:
        study = read_study(Path(report["study_file"]))
        study["base_concept"] = report["base_concept"]
        project = load_project(study["project"])
        base = {item.concept_id: item for item in project.concepts()}[study["base_concept"]]
        name = report["optimum"]["name"]
        if label != "nominal":
            name = f"{name}_at_{t:g}".replace(".", "p")
        params = project.concept({**base.model_dump(), **report["optimum"]["values"], "thickness_mm": t,
                                  "concept_id": name})
        run_m4_to_m8_pipeline(run_dir=run_dir, concept_parameters=[params], project=project)
    plan, _ = read_plan(run_dir)
    done = {c.dvp_id for c in assess_run(run_dir, write=False).cases if c.solver_status == "COMPLETED"} if resume else set()
    for case in plan["cae_load_cases"]:
        if case["dvp_id"] in done or (cases and case["dvp_id"] not in cases):
            continue
        record = _solve(run_dir, case["dvp_id"], low_memory)
        print(f"[M10] {case['dvp_id']} at {t:g} mm: {record['outcome']}", flush=True)
    m9 = assess_run(run_dir)
    rows = [{"dvp_id": c.dvp_id, "req_ids": c.req_ids, "screening_only": c.screening_only,
             "solver_status": c.solver_status, "acceptance": c.acceptance_outcome,
             "criteria": [item.model_dump() for item in c.criteria]} for c in m9.cases]
    judged = [r for r in rows if r["criteria"]]
    if any(r["acceptance"] == "FAIL" for r in judged):
        status = "NOT_CONFIRMED"
    elif judged and all(r["acceptance"] == "PASS" for r in judged):
        status = "CONFIRMED"
    else:
        status = "INCOMPLETE"
    unsolved = [r["dvp_id"] for r in rows if r["solver_status"] != "COMPLETED"]
    entry = {"status": status, "run": run_dir.name, "thickness_mm": t, "low_memory_solver": low_memory,
             "m9_cases": rows,
             "note": ("Cases with acceptance checks decide the status; the others are listed. "
                      + (f"Not solved: {', '.join(unsolved)}. " if unsolved else "")
                      + f"Solved at {t:g} mm ({label}).")}
    report["confirmation"] = combine(report.get("confirmation", {}).get("by_thickness", {}), label, entry)
    (study_out / REPORT).write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def combine(by_thickness: dict, label: str, entry: dict) -> dict:
    """The report's confirmation: the latest entry's details, the worst status over every thickness solved, and
    INCOMPLETE while the thinnest sheet is missing, because the robust search judged the gates there."""
    by_thickness = {**by_thickness, label: entry}
    missing = [name for name in ("nominal", "thinnest") if name not in by_thickness]
    overall = combined_status([item["status"] for item in by_thickness.values()])
    if overall == "CONFIRMED" and "thinnest" in missing:
        overall = "INCOMPLETE"
    return {**entry, "status": overall, "by_thickness": by_thickness,
            "note": entry["note"] + (f" Still to confirm: {', '.join(missing)} sheet." if missing else "")}
