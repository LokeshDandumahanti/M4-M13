"""Points and weights of the M5 score, and how firmly they decide which concept comes first."""

from __future__ import annotations

from core.project import Project
from schemas.pipeline import ScreeningResult

# A concept this close to the first is put to the engineer as well. One design study kept concepts within 4%
# (frame_thesis in the pack's basis.yaml). It is a choice, not a standard.
CLOSE_BAND = 0.04
NAMES = {"dfm": "forming rules", "mass": "mass", "stress": "stress", "stiffness": "stiffness", "modal": "first mode"}


def criterion_points(scoring: dict, limits: dict[str, float], max_mass_g: float, mass_g: float, values: dict) -> dict[str, float]:
    """Points from 0 to 100 for each criterion of a concept whose limits all have a value."""
    def points(ratio: float) -> float:
        return max(0.0, min(100.0, ratio * 100.0))

    earned = {"dfm": 100.0, "mass": points((max_mass_g - mass_g) / float(scoring["mass_score_headroom_g"]))}
    if "stress" in limits:
        earned["stress"] = min(100.0, limits["stress"] / max(values["stress"], 1.0) * float(scoring["stress_score_full_points"]))
    stiffness = [values[metric] / limits[metric] for metric in ("stiffness_z", "stiffness_x") if metric in limits]
    if stiffness:
        earned["stiffness"] = points(min(stiffness))
    if "first_mode" in limits:
        earned["modal"] = points(values["first_mode"] / limits["first_mode"])
    return earned


def weighted_score(scoring: dict, earned: dict[str, float]) -> float:
    structure = sum(share * earned[name] for name, share in scoring["structural_subweights"].items() if share)
    weights = scoring["weights"]
    return round(weights["dfm"] * 100 + weights["mass"] * earned["mass"] + weights["structure"] * structure, 2)


def criterion_weights(scoring: dict) -> dict[str, float]:
    """The share of the whole score that each criterion carries."""
    weights = scoring["weights"]
    return {"dfm": weights["dfm"], "mass": weights["mass"],
            **{name: weights["structure"] * share for name, share in scoring["structural_subweights"].items() if share}}


def smallest_flip(weights: dict[str, float], lead: dict[str, float]) -> dict | None:
    """The smallest change of one weight that brings two concepts level, with the others scaled to keep a sum of 1.

    ``lead`` is the first concept's points minus the other's. None means that no single weight can do it.
    """
    best = None
    for name, weight in weights.items():
        if weight >= 1.0:
            continue
        others = sum(share * lead[key] for key, share in weights.items() if key != name) / (1.0 - weight)
        if others == lead[name]:
            continue
        level = others / (others - lead[name]) + 0.0  # turns -0.0, which prints as "-0%", into 0.0
        if 0.0 <= level <= 1.0 and (best is None or abs(level - weight) < abs(best["to"] - best["from"])):
            best = {"criterion": name, "from": weight, "to": level}
    return best


def check_ranking(result: ScreeningResult, project: Project) -> dict:
    """Say whether the weights decided the first place, and what it would take to change it. It changes no score."""
    scoring, checks = project.screening_model, project.spec.screening.checks
    limits = {check.metric: float(project.lookup(check.limit)) for check in checks}
    passed = [score for score in result.scores if score.gate_status == "ELIGIBLE" and score.weighted_score is not None]
    weights = criterion_weights(scoring)
    earned = {score.concept_id: criterion_points(scoring, limits, project.mass_limit_g, score.mass_g, {
        "stress": score.coarse_max_von_mises_MPa, "first_mode": score.coarse_first_mode_Hz,
        "stiffness_z": score.coarse_vertical_stiffness_kN_mm, "stiffness_x": score.coarse_fore_aft_stiffness_kN_mm})
        for score in passed}
    # A concept that passes its must-have checks already has full points here, so these cannot separate two of them.
    fixed = [name for name in weights if name in ("dfm", "stiffness", "modal")]
    rivals = []
    for other in passed[1:]:
        first = passed[0]
        gap = first.weighted_score - other.weighted_score
        lead = {name: earned[first.concept_id][name] - earned[other.concept_id][name] for name in weights}
        rivals.append({"concept_id": other.concept_id, "gap": round(gap, 2),
                       "close": gap <= CLOSE_BAND * first.weighted_score, "smallest_change": smallest_flip(weights, lead)})
    close = [item["concept_id"] for item in rivals if item["close"]]
    dropped = len(result.scores) - len(passed)

    share = sum(weights[name] for name in fixed)
    findings = []
    if not passed:
        findings.append("No concept passed every must-have check, so there is no ranking.")
    elif len(passed) == 1:
        findings.append(f"Only {passed[0].concept_id} passed every must-have check"
                        + (f", and {dropped} other concept{'s' if dropped > 1 else ''} did not" if dropped else "")
                        + ". The scores compared nothing, so the weights played no part in the choice.")
    for item in rivals:
        change = item["smallest_change"]
        findings.append(f"{item['concept_id']} is {item['gap']:g} points behind {passed[0].concept_id}. " + (
            f"It draws level if the weight of {NAMES[change['criterion']]} goes from {change['from']:.0%} to {change['to']:.0%}."
            if change else "No change of a single weight puts it first."))
    if close:
        findings.append(f"Within {CLOSE_BAND:.0%} of the first: {', '.join(close)}. Treat them as equal and choose with a recorded reason.")
    findings.append(f"{share:.0%} of the score is the same for every passing concept ({', '.join(NAMES[name] for name in fixed)}), "
                    "because the must-have checks already ask for the full-point value. "
                    f"Only {' and '.join(NAMES[name] for name in weights if name not in fixed)} can separate them.")
    return {
        "status": "NO_COMPARISON" if len(passed) < 2 else "CLOSE" if close else "CLEAR",
        "passed": [score.concept_id for score in passed], "dropped": dropped, "close_band": CLOSE_BAND,
        "criteria": [{"name": NAMES[name], "weight": round(weight, 6), "same_for_all": name in fixed,
                      "points": {cid: round(values[name], 2) for cid, values in earned.items()}} for name, weight in weights.items()],
        "rivals": rivals, "findings": findings,
    }
