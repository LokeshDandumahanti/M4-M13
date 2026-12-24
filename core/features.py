"""Holes, bends and flanges that a template reports, and the forming rules run on them."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import Field

from core.family import Strict

HOLES = ("bolt_hole", "locating_hole", "slot")


class Feature(Strict):
    """One formed or cut feature. ``measures`` holds the distances its template knows, in mm."""
    tag: str
    kind: Literal["bolt_hole", "locating_hole", "slot", "bend", "flange", "relief", "weld", "pressed", "bend_rib"]
    position_mm: tuple[float, float, float]
    axis: tuple[float, float, float]
    size_mm: float = Field(ge=0.0, description="Hole diameter, slot width, inside bend radius, flat flange length, "
                                               "weld length, relief width or the width of a pressed shape. A relief of 0 is one that the bend needs and lacks")
    measures: dict[str, float] = {}

    def value(self, measure: str) -> float | None:
        return self.size_mm if measure == "size_mm" else self.measures.get(measure)


TERM = re.compile(r"(?:(\d+(?:\.\d+)?)\*)?([tRd])")


def formula(text: str) -> dict[str, float]:
    """Read ``a*t + b*R + c*d`` as factors. Nothing else is accepted, and nothing is executed."""
    factors: dict[str, float] = {}
    for part in text.replace(" ", "").split("+"):
        match = TERM.fullmatch(part)
        if not match or match[2] in factors:
            raise ValueError(f"'{text}' is not a limit of the form a*t + b*R (t thickness, R inside radius, d hole diameter)")
        factors[match[2]] = float(match[1] or 1.0)
    return factors


class Rule(Strict):
    """A forming rule: every feature of these kinds needs at least, or at most, this much of one measure."""
    label: str
    kinds: tuple[str, ...]
    measure: str
    limit_is: Literal["factor_t", "formula", "diameter_mm", "mm"] = "formula"
    default: str | float | None = None
    bound: Literal["at_least", "at_most"] = "at_least"
    only_if_measured: bool = False        # a feature without this measure has nothing to measure to
    message: str = "{feature}: {value} mm < {limit} mm"
    limit_decimals: int = 2
    metric: str | None = None
    note: str | None = None


class RuleFile(Strict):
    rules: dict[str, Rule]


class RuleUse(Strict):
    """How a project applies one rule: its requirement, where the limit comes from, and any feature left out."""
    requirement: str
    limit: str | None = None
    message: str | None = None
    not_checked: dict[str, str] = {}


class RuleResult(Strict):
    rule: str
    label: str
    status: Literal["PASS", "FAIL", "NOT_APPLICABLE", "NOT_EVALUATED"]
    requirement: str
    feature: str | None = None
    value_mm: float | None = None
    limit_mm: float | None = None
    checked: tuple[str, ...] = ()
    not_checked: dict[str, str] = {}
    message: str | None = None


def rule_limit(rule: Rule, source, sizes: dict[str, float]) -> float:
    """Turn a stated limit into millimetres for one feature."""
    source = rule.default if source is None else source
    if source is None:
        raise ValueError(f"The rule '{rule.label}' has no limit.")
    if isinstance(source, str):
        return sum(factor * sizes[name] for name, factor in formula(source).items())
    if rule.limit_is == "mm":
        return float(source)
    return float(source) * sizes["t"] if rule.limit_is == "factor_t" else float(source) / 2.0


def run_rule(name: str, rule: Rule, use: RuleUse, source, features: list[Feature] | None,
             thickness: float, radius: float) -> RuleResult:
    """Apply one rule to every matching feature and report the one with the least margin."""
    def result(status, **fields):
        return RuleResult(rule=name, label=rule.label, status=status, requirement=use.requirement, **fields)

    if features is None:
        return result("NOT_EVALUATED")
    matching = [item for item in features if item.kind in rule.kinds]
    skipped = {item.tag: use.not_checked[item.tag] for item in matching if item.tag in use.not_checked}
    if rule.only_if_measured:
        skipped.update({item.tag: "Nothing to measure to on this panel." for item in matching
                        if item.tag not in skipped and item.value(rule.measure) is None})
    checked = [item for item in matching if item.tag not in skipped]
    if not checked:
        return result("NOT_APPLICABLE", not_checked=skipped)
    if unknown := {item.tag: "The template gives no measurement." for item in checked if item.value(rule.measure) is None}:
        return result("NOT_EVALUATED", not_checked={**skipped, **unknown})
    rows = [(item.value(rule.measure), rule_limit(rule, source, {"t": thickness, "R": radius, "d": item.size_mm}), item.tag)
            for item in checked]
    sign = 1.0 if rule.bound == "at_least" else -1.0
    value, limit, tag = min(rows, key=lambda row: sign * (row[0] - row[1]))
    message = None
    if sign * (value - limit) < -1e-6:
        message = use.message or rule.message
        for key, text in {"feature": tag, "value": f"{value:.2f}", "limit": f"{limit:.{rule.limit_decimals}f}"}.items():
            message = message.replace("{" + key + "}", text)
        message = f"{use.requirement}: {message}"
    return result("FAIL" if message else "PASS", feature=tag, value_mm=round(value, 4), limit_mm=round(limit, 4),
                  checked=tuple(item.tag for item in checked), not_checked=skipped, message=message)


def read_kinds(path: Path) -> set[str]:
    """Kinds of feature that a concept reported. A rib across a bend is pressed too, so it counts as both."""
    kinds = {item["kind"] for item in json.loads(path.read_text(encoding="utf-8"))["features"]}
    return kinds | {"pressed"} if "bend_rib" in kinds else kinds


def read_holes(path: Path) -> dict[str, str]:
    """Tags and kinds of the holes and slots a concept reported. A slotted bolt hole has the shape of a slot."""
    features = json.loads(path.read_text(encoding="utf-8"))["features"]
    return {item["tag"]: "slot" if "slot_length_mm" in item["measures"] else item["kind"] for item in features if item["kind"] in HOLES}
