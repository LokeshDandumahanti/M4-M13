"""Pydantic data contracts for modules M4 through M8."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


# --- M4: Requirements to Concepts ---

class ConceptParameters(BaseModel):
    """Named dimensions of one concept.

    The family pack that declares the template also declares the dimensions and their
    ranges. A project adds text labels and tighter limits: see ``Project.concept``.
    """
    model_config = ConfigDict(extra="allow")

    concept_id: str
    template_name: str

    @model_validator(mode="before")
    @classmethod
    def match_the_family_pack(cls, values):
        from core.family import IDENTITY, family_of_template

        if not isinstance(values, dict) or not isinstance(values.get("template_name"), str):
            return values
        labels = {key: value for key, value in values.items() if key in IDENTITY or isinstance(value, str)}
        numbers = {key: value for key, value in values.items() if key not in labels}
        template = values["template_name"]
        return {**labels, **family_of_template(template).check(template, numbers)}


class TaggedRegion(BaseModel):
    """Geometric selector so Gmsh/CalculiX find faces/edges reliably after parameter edits."""
    tag: str
    entity_type: Literal["face", "edge", "point"]
    centroid_mm: tuple[float, float, float]
    normal: tuple[float, float, float] | None = None
    bbox_min_mm: tuple[float, float, float]
    bbox_max_mm: tuple[float, float, float]


class Interface(BaseModel):
    """One connection between the bracket and its surroundings."""
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    role: Literal["fixed", "loaded", "contact", "datum", "keep_out"]
    region_tag: str
    joint: str
    clamp_face: str | None = None
    clamp_radius_mm: float | None = Field(default=None, gt=0.0)
    bears_along: Literal["+x", "-x", "+y", "-y", "+z", "-z"] | None = None
    cases: list[str] = Field(default_factory=list)

    @property
    def set_name(self) -> str:
        return "NSET_" + self.id.upper()


class ConceptArtifact(BaseModel):
    """Output bundle per concept from M4."""
    parameters: ConceptParameters
    step_path: str
    script_path: str
    mass_g: float
    bbox_mm: tuple[float, float, float]
    tagged_regions: list[TaggedRegion]
    load_path_image_path: str | None = None


# --- M5: Concept Screening & Selection ---

class ScreeningCheck(BaseModel):
    name: str
    status: Literal["PASS", "FAIL", "NOT_EVALUATED"]
    value: float | None = None
    operator: str | None = None
    limit: float | None = None
    unit: str = ""
    margin: float | None = None


class ScreeningMeshSensitivity(BaseModel):
    comparison_mesh_size_mm: float
    status: Literal["UNCHANGED", "OUTCOME_CHANGED", "NOT_EVALUATED"]
    analysis_method: str | None = None
    checks: list[ScreeningCheck] = Field(default_factory=list)
    changed_checks: list[str] = Field(default_factory=list)


class ConceptScore(BaseModel):
    """Coarse FEA and DFM metrics for one concept."""
    concept_id: str
    mass_g: float
    dfm_pass: bool
    dfm_violations: list[str] = Field(default_factory=list)
    coarse_max_von_mises_MPa: float | None
    coarse_first_mode_Hz: float | None
    coarse_vertical_stiffness_kN_mm: float | None
    coarse_fore_aft_stiffness_kN_mm: float | None = None
    coarse_analysis_method: str = "unspecified"
    coarse_stress_statistic: str = "99.5th percentile"
    weighted_score: float | None
    gate_status: Literal["ELIGIBLE", "FLAGGED", "NOT_EVALUATED"] = "NOT_EVALUATED"
    gate_checks: list[ScreeningCheck] = Field(default_factory=list)
    gate_notes: list[str] = Field(default_factory=list)
    mesh_sensitivity: ScreeningMeshSensitivity | None = None
    ai_rationale: str


class ScreeningResult(BaseModel):
    """M5 output: comparison matrix and engineer-selected concept."""
    scores: list[ConceptScore]
    recommended_concept_id: str | None
    selected_concept_id: str | None = None
    selection_rationale: str = ""
    methodology_notes: list[str] = Field(default_factory=list)


# --- M6: Design Risk Analysis (DFMEA) ---

class DfmeaRow(BaseModel):
    """AIAG-VDA 7-step DFMEA item linked to prevention rules and detection tests."""
    item_id: str
    function_and_req_ids: list[str]
    failure_mode: str
    failure_effect: str
    severity: int | None = Field(default=None, ge=1, le=10)
    failure_cause: str
    prevention_control: str
    occurrence: int | None = Field(default=None, ge=1, le=10)
    detection_control: str
    detection: int | None = Field(default=None, ge=1, le=10)
    action_priority: Literal["H", "M", "L", "PENDING_REVIEW"] = "PENDING_REVIEW"
    special_characteristic: Literal["Safety", "Fit_Function", "None"] = "None"
    linked_dvp_id: str | None = None


# --- M7: Requirements to Test Cases (DVP) ---

PROBE_UNITS = {
    "peak_von_mises": "MPa", "displacement": "mm", "residual_displacement": "mm", "stiffness": "kN/mm",
    "first_frequency": "Hz", "plastic_strain": "mm/mm",
}


class Probe(BaseModel):
    """One named result: what is read, at which interface and in which direction."""
    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^\w+$")
    kind: Literal["peak_von_mises", "displacement", "residual_displacement", "stiffness", "first_frequency",
                  "plastic_strain"]
    interface: str | None = None
    direction: Literal["x", "y", "z", "magnitude"] | None = None
    unit: str

    @model_validator(mode="after")
    def unit_and_place_fit_the_kind(self):
        if self.unit != PROBE_UNITS[self.kind]:
            raise ValueError(f"probe '{self.name}' is a {self.kind}, so its unit is {PROBE_UNITS[self.kind]}, not {self.unit}")
        directions = {"displacement": {"x", "y", "z", "magnitude"}, "residual_displacement": {"magnitude"},
                      "stiffness": {"x", "y", "z"}}.get(self.kind)
        if directions is None:
            if self.interface or self.direction:
                raise ValueError(f"probe '{self.name}' covers the whole part, so it has no interface or direction")
        elif not self.interface or self.direction not in directions:
            raise ValueError(f"probe '{self.name}' needs an interface and a direction out of {sorted(directions)}")
        return self


class AcceptanceCheck(BaseModel):
    metric: str = Field(description="Name of the probe that this check reads")
    operator: Literal["<", "<=", ">", ">="]
    limit: float
    unit: str


class ReportCriterion(BaseModel):
    id: str
    requirement_id: str
    text: str


class DvpLoadCase(BaseModel):
    """Machine-readable CAE load case or physical test procedure linked to RTM."""
    dvp_id: str
    load_case_id: str
    name: str
    verification_type: Literal["CAE", "PHYSICAL_TEST"]
    analysis_type: Literal["linear_static", "nonlinear_static", "modal", "fatigue_post", "rig_test"]
    req_ids: list[str]
    fixture_tags: list[str]
    load_target_tag: str
    force_vector_N: tuple[float, float, float] = (0.0, 0.0, 0.0)
    moment_vector_Nm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    unload_after_load: bool = False
    acceptance_criterion: str
    probes: list[Probe] = Field(default_factory=list)
    acceptance_checks: list[AcceptanceCheck] = Field(default_factory=list)
    report_criteria: list[ReportCriterion] = Field(default_factory=list)
    acceptance_status: Literal["DEFINED", "PARTIAL", "INCOMPLETE"] = "INCOMPLETE"
    modeling_limitations: list[str] = Field(default_factory=list)
    sample_size: int = 0
    instrumentation: list[str] = Field(default_factory=list)


# --- M8: CAD to CAE Model ---

class MeshQualityReport(BaseModel):
    """Mesh diagnostics and SOP compliance output from M8."""
    concept_id: str
    mesh_file: str
    element_type: str
    node_count: int
    element_count: int
    min_jacobian: float
    max_aspect_ratio: float
    sop_compliant: bool
    sop_deviations: list[str] = Field(default_factory=list)
    local_refinement_evidence: dict[str, float | str] = Field(default_factory=dict)
    ai_deviation_explanation: str = ""


class SolverDeckArtifact(BaseModel):
    """Generated CalculiX input deck for a single DVP load case."""
    dvp_id: str
    concept_id: str
    inp_path: str
    mesh_report: MeshQualityReport


class DeckFile(BaseModel):
    """One file a solver deck needs, with its run-relative path and SHA-256."""
    file: str
    sha256: str


class DeckManifestEntry(BaseModel):
    """One planned CAE case and the exact files its deck consumes."""
    dvp_id: str
    load_case_id: str
    analysis_type: str
    req_ids: list[str]
    deck: str
    files: list[DeckFile]
    preflight_status: Literal["PASS", "FAIL", "NOT_CHECKED"] = "NOT_CHECKED"
    screening_only: bool = False


class DeckManifest(BaseModel):
    """M8 output contract: every deck written for the run and its input hashes."""
    schema_name: Literal["vaiper.deck_manifest"] = "vaiper.deck_manifest"
    schema_version: str = "1.0.0"
    run_id: str
    concept_id: str
    created_at: datetime
    plan_file: str = "m7_dvp/dvp_package.json"
    plan_sha256: str
    mesh_report_sha256: str
    units: dict[str, str] = Field(default_factory=lambda: {
        "length": "mm", "force": "N", "stress": "MPa", "mass": "tonne", "frequency": "Hz"})
    decks: list[DeckManifestEntry]


class VerificationEvidenceRecord(BaseModel):
    """Core fields of verification_evidence/<id>.json. Solver and review records add more."""
    model_config = {"extra": "allow"}
    schema_name: Literal["vaiper.verification_evidence"] = "vaiper.verification_evidence"
    schema_version: str = "1.0.0"
    id: str
    run_id: str
    activity_id: str
    requirement_ids: list[str]
    source: str
    plan_sha256: str
    criterion: str
    recorded_at: datetime
    closes_requirement: bool = False
    file: str
    outcome: str | None = None
    observed_result: str | None = None
    inputs: list[DeckFile] = Field(default_factory=list)
    output_files: list[str] = Field(default_factory=list)
    solver_result: dict | None = None


# --- M9: Solve and assess ---

class M9CriterionResult(BaseModel):
    """Outcome of one acceptance check for one CAE case."""
    metric: str
    operator: str
    limit: float
    unit: str
    value: float | None = None
    status: Literal["PASS", "FAIL", "NOT_AVAILABLE", "NOT_EVALUATED"]
    reason: str = ""


class M9CaseReport(BaseModel):
    """Assessment of one planned CAE case, keeping its four statuses separate."""
    dvp_id: str
    load_case_id: str
    analysis_type: str
    req_ids: list[str]
    screening_only: bool
    evidence_id: str | None = None
    solver_status: Literal["COMPLETED", "NOT_RUN", "BLOCKED", "FAILED", "TIMED_OUT", "CANCELLED"]
    model_currency: Literal["CURRENT", "STALE_MODEL", "STALE_PLAN", "NO_EVIDENCE"]
    numeric_results: dict[str, float | None] = Field(default_factory=dict)
    numeric_units: dict[str, str] = Field(default_factory=dict)
    criteria: list[M9CriterionResult] = Field(default_factory=list)
    acceptance_outcome: Literal["PASS", "FAIL", "INCOMPLETE", "NOT_EVALUATED", "NOT_CONFIGURED"]
    engineering_validity: str = "NOT_ASSESSED"
    notes: list[str] = Field(default_factory=list)


class M9Report(BaseModel):
    """M9 output contract: criterion-level status for every planned CAE case."""
    schema_name: Literal["vaiper.m9_case_report"] = "vaiper.m9_case_report"
    schema_version: str = "1.0.0"
    run_id: str
    concept_id: str | None
    created_at: datetime
    plan_sha256: str
    deck_manifest_sha256: str | None = None
    summary: dict[str, int]
    cases: list[M9CaseReport]


# --- Shared Gate & AI Audit Backbone ---

class GateApproval(BaseModel):
    """Human-in-the-loop sign-off record at each module gate."""
    module_id: Literal["M4", "M5", "M6", "M7", "M8"]
    approved: bool
    checks_passed: bool | None = None
    approver: str
    timestamp: datetime
    notes: str = ""


class AiLogEntry(BaseModel):
    """Traceable AI action log for M19 dossier and M20 change impact."""
    module_id: str
    step_name: str
    sources_used: list[str]
    inputs_summary: str
    output_path: str
    deterministic_checks_passed: bool
    timestamp: datetime
