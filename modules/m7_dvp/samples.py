"""What a number of samples can show when every one of them passes."""

from __future__ import annotations

import math
import re

CONFIDENCE = 0.90
TARGET = 0.90


def shown_reliability(samples: int, confidence: float = CONFIDENCE) -> float:
    """The share of all parts that would pass, shown at this confidence when ``samples`` parts are tested and none fails.

    From the success-run theorem: 1 - confidence = reliability ** samples.
    """
    if samples < 1 or not 0.0 < confidence < 1.0:
        raise ValueError("At least one sample and a confidence between 0 and 1 are needed.")
    return (1.0 - confidence) ** (1.0 / samples)


def samples_needed(reliability: float = TARGET, confidence: float = CONFIDENCE) -> int:
    """The fewest samples, none failing, that show this reliability."""
    if not (0.0 < reliability < 1.0 and 0.0 < confidence < 1.0):
        raise ValueError("Reliability and confidence must lie between 0 and 1.")
    return math.ceil(math.log(1.0 - confidence) / math.log(reliability) - 1e-9)


def sample_check(plan: dict) -> dict:
    """The sample count of every test in a saved plan, and what it shows if no sample fails."""
    rows = []
    for test in plan["physical_tests"]:
        rows.append({"dvp_id": test["dvp_id"], "name": test["name"], "stated": str(test["sample_size"] or ""),
                     "samples": test["sample_size"] or None})
    for activity in plan["planned_verification"]:
        stated = activity["sample_plan"]
        if stated.startswith("To be confirmed"):
            continue
        count = re.match(r"\d+", stated)
        rows.append({"dvp_id": activity["dvp_id"], "name": activity["name"], "stated": stated,
                     "samples": int(count.group()) if count else None})
    for row in rows:
        row["shown_reliability"] = round(shown_reliability(row["samples"]), 4) if row["samples"] else None
    needed = samples_needed()
    counted = [row["samples"] for row in rows if row["samples"]]
    findings = [f"{needed} samples with no failure show that 90% of parts would pass, at 90% confidence."]
    if counted and max(counted) < needed:
        findings.append(f"The largest sample here is {max(counted)}. If none fails, that shows {shown_reliability(max(counted)):.0%}. "
                        "These tests can find a problem, but they cannot prove the part reliable.")
    if missing := [row["dvp_id"] for row in rows if not row["samples"]]:
        findings.append("No sample count is stated for " + ", ".join(missing) + ".")
    return {"confidence": CONFIDENCE, "tests": rows, "findings": findings}
