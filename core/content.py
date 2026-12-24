"""Failure modes, load cases and tests that a project lists as data, and the fields they can fill in."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, model_validator

from core.family import ConfigError, Strict, parse, read_yaml
from schemas.pipeline import Probe, ReportCriterion

FIELD = re.compile(r"\{([A-Za-z_][\w.\-]*)(?::(g|,))?\}")
GRAVITY_M_S2 = 9.81


class StartingRatings(Strict):
    """Judgment prompts for an engineer. They are never final ratings."""
    occurrence: int = Field(ge=1, le=10)
    detection: int = Field(ge=1, le=10)
    occurrence_reason: str
    detection_reason: str


FeatureKind = Literal["bolt_hole", "locating_hole", "slot", "bend", "flange", "relief", "weld", "pressed"]


def applies(entry, kinds: set[str] | None) -> bool:
    """Whether an entry belongs to a concept with these feature kinds. When they are not known, every entry stays in."""
    return entry.needs is None or kinds is None or entry.needs in kinds


class FailureMode(Strict):
    item_id: str
    needs: FeatureKind | None = None      # only for a concept with this kind of feature
    function_and_req_ids: tuple[str, ...] = Field(min_length=1)
    failure_mode: str
    failure_effect: str
    severity: int | None = Field(default=None, ge=1, le=10)
    failure_cause: str
    prevention_control: str
    detection_control: str
    special_characteristic: Literal["Safety", "Fit_Function", "None"] = "None"
    linked_dvp_id: str
    starting_ratings: StartingRatings | None = None


class SupportReaction(Strict):
    """Reaction at one rear support of a rigid mass on four supports, under a level acceleration.

    ``accel_g`` is a path in the requirements file, or the number a cited regulation gives.
    """
    accel_g: str | float
    direction: float
    mass_kg: str
    cg_height_mm: str
    spacing_mm: str


class ForceRule(Strict):
    """A stated vector, the reaction of a carried mass, or the sum of both."""
    vector: str | None = None
    mass_on_four_supports: SupportReaction | None = None

    @model_validator(mode="after")
    def has_a_part(self):
        if self.vector is None and self.mass_on_four_supports is None:
            raise ValueError("give vector, mass_on_four_supports or both")
        return self


class Check(Strict):
    metric: str
    operator: Literal["<", "<=", ">", ">="]
    limit: str
    unit: str


class LoadCase(Strict):
    dvp_id: str
    load_case_id: str
    name: str
    analysis_type: Literal["linear_static", "nonlinear_static", "modal"]
    req_ids: str | tuple[str, ...]
    loaded: str | None = None
    force: str | ForceRule | None = None
    moment: str | None = None
    applied_at: Literal["interface", "carried_mass"] = "interface"
    unload_after_load: bool = False
    acceptance_criterion: str
    acceptance_status: Literal["DEFINED", "PARTIAL", "INCOMPLETE"] = "INCOMPLETE"
    modeling_limitations: tuple[str, ...] = ()
    probes: tuple[Probe, ...] = Field(min_length=1)
    acceptance_checks: tuple[Check, ...] = ()


class PhysicalTest(Strict):
    dvp_id: str
    needs: FeatureKind | None = None      # only for a concept with this kind of feature
    load_case_id: str
    name: str
    req_ids: str | tuple[str, ...]
    fixture_tags: tuple[str, ...] = ()
    load_target_tag: str
    report_criteria: tuple[ReportCriterion, ...] = ()
    acceptance_criterion: str
    sample_size: int = 0
    instrumentation: tuple[str, ...] = ()


class TestSheet(Strict):
    fasteners: str
    datum: str
    load: str


class WorkingLoad(Strict):
    """What the detailed model of an unloading case needs, and the rig test that answers the same requirement."""
    rig_test: str
    rig_criterion: str
    references: dict[str, dict[str, str]]
    sheet: TestSheet


class FailureModeFile(Strict):
    modes: tuple[FailureMode, ...]


class LoadCaseFile(Strict):
    must_be_planned: tuple[str, ...] = ()
    cases: tuple[LoadCase, ...]


class VerificationFile(Strict):
    planned: str | None = None
    tests: tuple[PhysicalTest, ...] = ()
    working_load: WorkingLoad | None = None


# Which list each file holds, its model, and the field that names an entry.
FILES = {
    "failure_modes.yaml": ("modes", FailureModeFile, "item_id"),
    "load_cases.yaml": ("cases", LoadCaseFile, "dvp_id"),
    "verification.yaml": ("tests", VerificationFile, "dvp_id"),
}


def read_content(name: str, folder, family_folder):
    """Read one content file. An entry with ``from: <id>`` starts from the pack's entry and changes what it states."""
    key, model, _ = FILES[name]
    path = folder / name
    data = read_yaml(path)
    library = read_yaml(family_folder / name).get("library") or {}
    entries = []
    for entry in data.get(key) or []:
        if isinstance(entry, dict) and "from" in entry:
            if entry["from"] not in library:
                raise ConfigError(f"{path}: the family pack has no entry '{entry['from']}' in {name}.")
            entry = {**library[entry["from"]], **{k: v for k, v in entry.items() if k != "from"}}
        entries.append(entry)
    return parse(model, {**data, key: entries}, path)


def fill(text: str, value_of) -> str:
    """Replace ``{path}``, ``{path:g}`` and ``{path:,}`` with declared values. No other expression is accepted."""
    def one(match: re.Match) -> str:
        value = value_of(match[1])
        return format(value, match[2]) if match[2] else str(value)

    filled = FIELD.sub(one, text)
    if "{" in FIELD.sub("", text) or "}" in FIELD.sub("", text):
        raise ConfigError(f"Only a field such as {{material.min_yield_MPa:g}} can stand in braces: {text}")
    return filled


def force_vector(rule: str | ForceRule | None, project, case_id: str) -> tuple[float, float, float]:
    if rule is None:
        return 0.0, 0.0, 0.0
    if isinstance(rule, str):
        vector = project.lookup(rule)
        if not isinstance(vector, list) or len(vector) != 3:
            raise ValueError(f"Load case {case_id} must define {rule} as a 3-axis [X, Y, Z] vector")
        return tuple(float(value) for value in vector)
    stated = force_vector(rule.vector, project, case_id)
    spec = rule.mass_on_four_supports
    if spec is None:
        return stated
    accel = project.lookup(spec.accel_g) if isinstance(spec.accel_g, str) else spec.accel_g
    # A stated range is covered by its highest value.
    accel = max(accel) if isinstance(accel, list) else accel
    inertia = spec.direction * accel * GRAVITY_M_S2 * project.lookup(spec.mass_kg)
    reaction = inertia / 4, 0.0, inertia * project.lookup(spec.cg_height_mm) / (2 * project.lookup(spec.spacing_mm))
    return tuple(a + b for a, b in zip(stated, reaction)) if rule.vector else reaction
