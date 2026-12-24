"""Load a project file: one part, its concepts and where its approved inputs are."""

from __future__ import annotations

import hashlib
import json
import re
from copy import copy
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import Field, model_validator

from core.content import FILES, LoadCaseFile, fill, force_vector, read_content
from core.features import RuleUse
from core.family import (
    FAMILIES, IDENTITY, ROOT, ConfigError, Control, Family, Limits, Strict, load_family, parse, read_yaml,
)
from schemas.pipeline import ConceptParameters, Interface

PROJECTS = ROOT / "projects"
APPROVED_LINES = "approved_lines.json"   # a run's own copy of the approved lines it used


class ProjectParameter(Limits):
    """Narrow a pack parameter, or declare a text label when choices are given."""
    label: str | None = None
    aliases: tuple[str, ...] = ()
    choices: tuple[str, ...] = ()
    default: str | None = None
    control: Control | None = None


class Material(Strict):
    source: str       # path to the material block in the requirements file
    deck_name: str    # material name written in the solver decks


class Support(Strict):
    columns: tuple[int, int]
    label: str


class LoadPath(Strict):
    case: str
    force: str
    envelope: str
    load_at: tuple[float, float]
    supports: tuple[Support, ...] = Field(min_length=1)


class CadReview(Strict):
    locating_features: tuple[str, ...] = ()
    missing_locators: str | None = None
    locators_required: bool = False
    draft_locators: str | None = None
    open_items: tuple[str, ...] = ()


class Envelope(Strict):
    """Largest X, Y and Z size. ``limit_by`` picks another limit from a text parameter such as a position."""
    requirement: str
    limit: str
    place: str | None = None
    limit_by: dict[str, dict[str, str]] = {}


class WeldNut(Strict):
    """Size of the weld nut at one hole. Its corners are taken to point at the nearest edge."""
    across_flats_mm: float = Field(gt=0.0)

    @property
    def corner_radius_mm(self) -> float:
        return self.across_flats_mm / 3 ** 0.5


class Dfm(Strict):
    thickness_requirement: str
    envelope: Envelope
    mass_requirement: str
    mass_basis: str = ""
    weld_nuts: dict[str, WeldNut] = {}   # by the tag of the hole
    rules: dict[str, RuleUse]


class ScreeningLimit(Strict):
    """One structural screen. A metric without a limit is reported, not judged."""
    name: str
    metric: Literal["stress", "stiffness_z", "stiffness_x", "first_mode"]
    operator: Literal["<", "<=", ">="]
    limit: str
    unit: str


class Screening(Strict):
    model: str
    mass_limit: str
    stress_case: str
    checks: tuple[ScreeningLimit, ...]
    method_note: str


class CarriedMass(Strict):
    """A lumped mass held by one loaded interface, placed by its offset or by its absolute height."""
    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    interface: str
    mass_kg: str
    share: float = Field(default=1.0, gt=0.0, le=1.0)
    offset_mm: str | None = None
    height_mm: str | None = None
    attach_note: str = "Carried mass is attached at its centre of mass to the loaded interface"
    lump_note: str = "Lumped carried mass"

    @model_validator(mode="after")
    def one_position(self):
        if (self.offset_mm is None) == (self.height_mm is None):
            raise ValueError("give either offset_mm or height_mm")
        return self

    @property
    def set_name(self) -> str:
        return f"NSET_{self.id.upper()}_CG"


class DeckText(Strict):
    """Comments and optional output written in every deck of the project."""
    thickness_note: str = "CAD thickness; minimum manufacturing tolerance still requires evidence"
    coupling_note: str = "Rigid-body couplings (clamped region, REF NODE + ROT NODE)"
    material_note: str = "Material"
    print_reactions: bool = False


class SavedReference(Strict):
    """Inputs as they were when the results in baseline/ were saved. Only a check of the software uses them."""
    reference_concept: str = ""
    clamp_radius_mm: dict[str, float] = {}
    load_cases: dict[str, dict] = {}
    leave_out_rules: tuple[str, ...] = ()
    leave_out_modes: tuple[str, ...] = ()
    leave_out_concepts: tuple[str, ...] = ()


class LocatingText(Strict):
    label: str
    draft_note: str = ""


class WorkbenchText(Strict):
    """Words the workbench shows for this part. Nothing here is a limit or a result."""
    mass_label: str = "CAD mass / limit"
    cases_title: str = "CAE cases"
    load_path_label: str = "sizing load"
    locating: LocatingText | None = None
    case_notes: dict[str, str] = {}        # DVP ID to the criterion text shown in its place
    joint_labels: dict[str, str] = {}
    assembly_confirmation: str = "I reviewed the geometry, material, joints, fixture and measurement reference."
    assistant_facts: tuple[str, ...] = ()  # paths of requirements the assistant is given


class WordedRequirement(Strict):
    """One requirement as its source document states it."""
    section: int
    text: str
    source_tags: tuple[str, ...]
    methods: tuple[str, ...]
    priority: str

    @property
    def assumption_ids(self) -> list[str]:
        return sorted(set(re.findall(r"\bA\d+\b", self.text)))


class WordedAssumption(Strict):
    topic: str
    value: str
    basis: str


class RequirementWording(Strict):
    """Text copied from the requirements document. The numbers a run uses stay in the requirements file."""
    document_id: str
    revision: str
    document: str
    document_sha256: str
    note: str = ""
    requirements: dict[str, WordedRequirement]
    assumptions: dict[str, WordedAssumption]


class ProjectFile(Strict):
    id: str
    name: str
    family: str
    family_version: str
    requirements: str
    requirement_wording: str | None = None   # the source document's own text, shown and never used as an input
    cae_sop: str
    concept_group: str
    test_only: bool = False                  # an invented part that only tests the software; the workbench does not offer it
    data_policy: Literal["local_only", "cloud_allowed"] = "local_only"   # where part data may be sent
    material: Material
    parameters: dict[str, ProjectParameter] = Field(default_factory=dict)
    load_path: LoadPath
    dfm: Dfm
    cad_review: CadReview = CadReview()
    k_factor: str | None = None   # path in the requirements file, for the flat pattern of a described sheet
    interfaces: tuple[Interface, ...]
    carried_mass: CarriedMass | None = None
    deck: DeckText = DeckText()
    screening: Screening
    workbench: WorkbenchText = WorkbenchText()
    reference_concept: str
    saved_reference: SavedReference = SavedReference()
    concepts: tuple[dict, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def reference_is_a_concept(self):
        ids = [item.get("concept_id") for item in self.concepts]
        if len(set(ids)) != len(ids):
            raise ValueError("two concepts have the same concept_id")
        if self.reference_concept not in ids:
            raise ValueError(f"reference_concept '{self.reference_concept}' is not in the concept list")
        return self

    @model_validator(mode="after")
    def interfaces_are_consistent(self):
        ids = [item.id for item in self.interfaces]
        if repeated := sorted({item for item in ids if ids.count(item) > 1}):
            raise ValueError(f"two interfaces have the ID '{repeated[0]}'")
        for role in ("fixed", "loaded"):
            if not any(item.role == role for item in self.interfaces):
                raise ValueError(f"no {role} interface is declared")
        for item in self.interfaces:
            if (item.role == "contact") != (item.bears_along is not None):
                raise ValueError(f"interface '{item.id}': bears_along belongs to contact interfaces, and each needs one")
            if item.cases and item.role != "contact":
                raise ValueError(f"interface '{item.id}': only a contact interface is switched per case")
        if self.carried_mass and self.carried_mass.interface not in [
                item.id for item in self.interfaces if item.role == "loaded"]:
            raise ValueError(f"carried_mass is held by '{self.carried_mass.interface}', which is not a loaded interface")
        return self


class Project:
    """A validated project with its family pack and approved inputs."""

    def __init__(self, path: Path, families: Path = FAMILIES):
        self.path, self.folder = path, path.parent
        self.spec: ProjectFile = parse(ProjectFile, read_yaml(path), path)
        self.id = self.spec.id
        self.family: Family = load_family(self.spec.family, families)
        if self.family.spec.version != self.spec.family_version:
            raise ConfigError(f"{path}: written for {self.family.id} {self.spec.family_version}, "
                              f"but the installed pack is {self.family.spec.version}.")
        unknown = [name for name, item in self.spec.parameters.items()
                   if not item.choices and name not in self.family.spec.parameters]
        if unknown:
            raise ConfigError(f"{path}: parameters.{unknown[0]}: family {self.family.id} has no such parameter.")
        for item in self.spec.interfaces:
            joint = self.family.interface_rules.joints.get(item.joint)
            if joint is None:
                raise ConfigError(f"{path}: interface '{item.id}': family {self.family.id} has no joint '{item.joint}'.")
            if joint.clamp != (item.clamp_radius_mm is not None and item.clamp_face is not None):
                raise ConfigError(f"{path}: interface '{item.id}': joint '{item.joint}' "
                                  f"{'needs' if joint.clamp else 'does not use'} clamp_face and clamp_radius_mm.")
        for name, use in self.spec.dfm.rules.items():
            if name not in self.family.rules:
                raise ConfigError(f"{path}: family {self.family.id} has no forming rule '{name}'.")
            if not use.limit and not self.family.rules[name].default:
                raise ConfigError(f"{path}: forming rule '{name}' needs a limit from this project.")
        for file in (self.requirements_path, self.sop_path):
            if not file.is_file():
                raise ConfigError(f"{path}: file not found: {file}")
        self.approved, self.approved_bytes, self.approved_source, self.approved_tests = None, b"", None, ()
        self.saved_inputs = False
        self.wording = self._read_wording()
        self.failure_modes, self.load_cases, self.verification = (
            read_content(name, self.folder, self.family.folder) for name in FILES)

    def _read_wording(self) -> RequirementWording | None:
        """Read the document's wording, and refuse it if it disagrees with the requirements file."""
        if not self.spec.requirement_wording:
            return None
        path = ROOT / self.spec.requirement_wording
        if not path.is_file():
            raise ConfigError(f"{self.path}: file not found: {path}")
        wording = parse(RequirementWording, json.loads(path.read_text(encoding="utf-8")), path)
        for key in ("document_id", "revision"):
            if getattr(wording, key) != self.requirements[key]:
                raise ConfigError(f"{path}: {key} differs from {self.spec.requirements}.")
        for req_id, item in self.requirements["requirements"].items():
            worded = wording.requirements.get(req_id)
            if worded is None:
                raise ConfigError(f"{path}: {req_id} has no wording.")
            for key in ("section", "source_tags", "methods", "priority", "assumption_ids"):
                mine, theirs = getattr(worded, key), item[key]
                if (sorted(mine) != sorted(theirs)) if isinstance(theirs, list) else (mine != theirs):
                    raise ConfigError(f"{path}: {req_id} {key} differs from {self.spec.requirements}.")
        return wording

    @property
    def requirements_path(self) -> Path:
        return ROOT / self.spec.requirements

    @property
    def sop_path(self) -> Path:
        return ROOT / self.spec.cae_sop

    @cached_property
    def requirements(self) -> dict:
        return json.loads(self.requirements_path.read_text(encoding="utf-8"))

    @cached_property
    def sop(self) -> dict:
        return yaml.safe_load(self.sop_path.read_text(encoding="utf-8"))

    def lookup(self, path: str):
        """Read one value from the requirements file by its dotted path."""
        value = self.requirements
        for key in path.split("."):
            if isinstance(value, list):
                value = {item.get("id"): item for item in value if isinstance(item, dict)}
            if not isinstance(value, dict) or key not in value:
                raise ConfigError(f"{self.spec.requirements} has no value at '{path}'.")
            value = value[key]
        return value

    @property
    def material(self) -> dict:
        return self.lookup(self.spec.material.source)

    @property
    def screening_model(self) -> dict:
        return self.lookup(self.spec.screening.model)

    def load_case(self, case_id: str) -> dict:
        for case in self.requirements["load_cases"]:
            if case["id"] == case_id:
                return case
        raise ConfigError(f"{self.spec.requirements} has no load case '{case_id}'.")

    @property
    def mass_limit_g(self) -> float:
        return float(self.lookup(self.spec.screening.mass_limit))

    def rule_source(self, name: str):
        """The project's own limit for a forming rule, or None to use the pack's."""
        path = self.spec.dfm.rules[name].limit
        return self.lookup(path) if path else None

    def envelope(self, params) -> tuple[str, list[float]]:
        """Name and size of the space this concept must fit in."""
        spec, place, path = self.spec.dfm.envelope, self.spec.dfm.envelope.place, self.spec.dfm.envelope.limit
        for key, choices in spec.limit_by.items():
            place = getattr(params, key)
            path = choices.get(place, path)
        return place or "envelope", self.lookup(path)

    def fill(self, text: str, **extra) -> str:
        """Fill the fields of a text from the requirements file, or from a named object such as concept."""
        def value_of(path: str):
            first, _, rest = path.partition(".")
            if first not in extra:
                return self.lookup(path)
            if rest not in extra[first]:
                raise ConfigError(f"{self.path}: '{path}' is not a declared field.")
            return extra[first][rest]
        return fill(text, value_of)

    def requirement_ids(self, source) -> list[str]:
        """Requirement IDs given directly, or by paths to lists of them."""
        result = []
        for item in [source] if isinstance(source, str) else source:
            result += self.lookup(item) if "." in item else [item]
        return result

    def case_force(self, case) -> tuple[float, float, float]:
        return force_vector(case.force, self, case.load_case_id)

    def interfaces(self, *roles: str) -> list[Interface]:
        return [item for item in self.spec.interfaces if not roles or item.role in roles]

    @property
    def coupled(self) -> list[Interface]:
        """Interfaces that get a rigid coupling, fixed ones first. This order numbers the reference nodes."""
        return self.interfaces("fixed") + self.interfaces("loaded")

    def mass_position(self, interface_centre) -> tuple[float, float, float]:
        """Centre of the carried mass, from its interface centre in this concept's geometry."""
        mass = self.spec.carried_mass
        x, y, z = interface_centre
        if mass.height_mm:
            return x, y, float(self.lookup(mass.height_mm))
        dx, dy, dz = self.lookup(mass.offset_mm)
        return x + dx, y + dy, z + dz

    def carried_mass_tonne(self) -> float:
        mass = self.spec.carried_mass
        return float(self.lookup(mass.mass_kg)) * mass.share / 1000.0

    def case_moment_Nm(self, case: dict) -> tuple[float, float, float]:
        """Moment about the loaded interface: the stated one, plus force times offset for a load at the carried mass."""
        moment = [float(value) for value in case.get("moment_vector_Nm", (0.0, 0.0, 0.0))]
        place = case.get("applied_at", "interface")
        if place == "interface":
            return tuple(moment)
        mass = self.spec.carried_mass
        if place != "carried_mass" or mass is None or mass.offset_mm is None:
            raise ConfigError(f"Load case '{case['id']}': applied_at '{place}' needs a carried mass with offset_mm.")
        x, y, z = self.lookup(mass.offset_mm)
        fx, fy, fz = case["force_vector_N"]
        arm = (y * fz - z * fy, z * fx - x * fz, x * fy - y * fx)
        return tuple(value + extra / 1000.0 for value, extra in zip(moment, arm))

    def concept(self, values: dict) -> ConceptParameters:
        """Check one concept against the pack and this project's tighter limits."""
        missing = [key for key in IDENTITY if not values.get(key)]
        if missing:
            raise ConfigError(f"Concept is missing {', '.join(missing)}.")
        labels = {name: item for name, item in self.spec.parameters.items() if item.choices}
        text = {}
        for name, item in labels.items():
            text[name] = values.get(name, item.default)
            if text[name] not in item.choices:
                raise ConfigError(f"{name} = {text[name]!r} is not one of {', '.join(item.choices)}.")
        numbers = {key: value for key, value in values.items() if key not in IDENTITY and key not in labels}
        checked = self.family.check(values["template_name"], numbers,
                                    {name: item for name, item in self.spec.parameters.items() if not item.choices})
        return ConceptParameters(**{key: values[key] for key in IDENTITY}, **text, **checked)

    def concepts(self) -> list[ConceptParameters]:
        return [self.concept(item) for item in self.spec.concepts]

    def reference_concept(self) -> ConceptParameters:
        return next(item for item in self.concepts() if item.concept_id == self.spec.reference_concept)

    def without_locator_gate(self) -> Project:
        """This project with missing locating features as a warning. Only for rebuilding results saved before the gate."""
        other = copy(self)
        review = self.spec.cad_review.model_copy(update={"locators_required": False})
        other.spec = self.spec.model_copy(update={"cad_review": review})
        return other

    def with_saved_inputs(self) -> Project:
        """This project with the inputs of the saved references. Only for checking the software against them."""
        other, old = copy(self), self.spec.saved_reference
        other.saved_inputs = True
        dfm = self.spec.dfm
        other.spec = self.spec.model_copy(update={
            "reference_concept": old.reference_concept or self.spec.reference_concept,
            "interfaces": tuple(item.model_copy(update={"clamp_radius_mm": old.clamp_radius_mm[item.id]})
                                if item.id in old.clamp_radius_mm else item for item in self.spec.interfaces),
            "dfm": dfm.model_copy(update={"rules": {k: v for k, v in dfm.rules.items() if k not in old.leave_out_rules}}),
            "concepts": tuple(item for item in self.spec.concepts if item["concept_id"] not in old.leave_out_concepts)})
        other.load_cases = parse(LoadCaseFile, {
            "must_be_planned": self.load_cases.must_be_planned,
            "cases": [{**case.model_dump(), **old.load_cases.get(case.load_case_id, {})} for case in self.load_cases.cases],
        }, self.path)
        other.failure_modes = self.failure_modes.model_copy(update={
            "modes": tuple(item for item in self.failure_modes.modes if item.item_id not in old.leave_out_modes)})
        return other

    def with_approved(self, path: Path, *, sha256: str | None = None) -> Project:
        """This project with the drafted lines an engineer approved, after its own rows.

        Every line is checked against today's sources. A saved run passes the hash it recorded instead, so that it
        reopens with exactly the lines it used.
        """
        from modules.agents import approved

        if self.approved:
            raise ConfigError("Approved lines are already loaded.")
        content = Path(path).read_bytes()
        if sha256 and hashlib.sha256(content).hexdigest() != sha256:
            raise ConfigError(f"{path} changed since this run was made.")
        file = approved.read_approved(content, self)
        if not sha256:
            approved.confirm(file, approved.book_of_part(file.part, self))
        other = copy(self)
        other.approved, other.approved_bytes, other.approved_source = file, content, Path(path)
        other.failure_modes = self.failure_modes.model_copy(
            update={"modes": (*self.failure_modes.modes, *approved.failure_modes(file))})
        other.approved_tests = approved.planned_tests(file)
        return other

    @cached_property
    def aliases(self) -> dict[str, tuple[str, ...]]:
        """Words for each dimension, in match order."""
        return {name: words + (self.spec.parameters[name].aliases if name in self.spec.parameters else ())
                for name, words in self.family.spec.aliases.items()}

    def input_files(self) -> list[Path]:
        """Every data file that decides a run's inputs."""
        own = sorted(path for path in self.folder.iterdir() if path.suffix in {".yaml", ".json"})
        wording = [ROOT / self.spec.requirement_wording] if self.spec.requirement_wording else []
        return [self.requirements_path, self.sop_path, *own, *(path for path in wording if path.resolve() not in
                                                               {item.resolve() for item in own}),
                *(path for path in self.family.files() if path.suffix == ".yaml")]


def run_project(run: Path) -> Project:
    """Load the project that made a run. Runs saved before projects existed belong to the default one."""
    try:
        saved = json.loads((run / "run_manifest.json").read_text(encoding="utf-8")).get("project")
    except (OSError, ValueError):
        saved = None
    if not saved:
        return load_project()
    project = load_project(ROOT / saved["file"] if saved.get("file") else saved["id"])
    if saved.get("saved_inputs"):
        project = project.with_saved_inputs()
    if lines := saved.get("approved_lines"):
        return project.with_approved(run / lines["file"], sha256=lines["sha256"])
    return project


def available_projects(root: Path = PROJECTS) -> tuple[list[Project], dict[str, str]]:
    """The projects that load, and the reason for each folder that does not."""
    projects, problems = [], {}
    for path in sorted(root.glob("*/project.yaml")):
        try:
            project = load_project(path)
            if project.id != path.parent.name:
                raise ConfigError(f"{path}: id is '{project.id}', but the folder is '{path.parent.name}'. Make them the same.")
            projects.append(project)
        except (ValueError, OSError) as exc:
            problems[path.parent.name] = str(exc)
    return projects, problems


def offered_projects() -> tuple[list[Project], dict[str, str]]:
    """The projects the workbench offers: all that load, without the ones that only test the software."""
    projects, problems = available_projects()
    return [project for project in projects if not project.spec.test_only], problems


def source_files() -> list[Path]:
    """Every code file that can change a run."""
    folders = ("core", "families", "modules", "schemas", "workbench")
    return [ROOT / "orchestrator.py", ROOT / "app.py", ROOT / "pyproject.toml",
            *sorted(path for folder in folders for path in (ROOT / folder).rglob("*.py"))]


@lru_cache(maxsize=None)
def _load(path: Path, families: Path) -> Project:
    return Project(path, families)


def load_project(path: Path | str | None = None, *, families: Path = FAMILIES) -> Project:
    """Load a project by file, folder or ID. With no path, load the default project."""
    if path is None:
        default = read_yaml(PROJECTS / "default.yaml")
        if set(default) != {"project"}:
            raise ConfigError(f"{PROJECTS / 'default.yaml'} must hold only 'project'.")
        path = str(default["project"])
    if isinstance(path, str) and not path.endswith(".yaml") and (PROJECTS / path).is_dir():
        path = PROJECTS / path
    path = Path(path)
    if path.is_dir():
        path = path / "project.yaml"
    if not path.is_file():
        raise ConfigError(f"Project file not found: {path}")
    return _load(path.resolve(), families)
