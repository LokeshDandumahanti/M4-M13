"""Where every rule, limit, load, failure mode, test and method of a project comes from.

``basis.yaml`` in the family pack covers what similar brackets share, and ``basis.yaml`` in the project folder covers
the part. Each lists its sources and says which item each source supports. The level is worked out here from the kind
of source and how it was read, so nobody can type one in. An item without a record is shown as missing, never hidden.

This describes where inputs come from. It is no result, no approval, and it changes nothing in a run.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from core.family import ConfigError, Strict, parse, read_yaml
from core.project import Project

NAME = "basis.yaml"
MODULES = {"M4": "Concepts and forming rules", "M5": "Screening and selection", "M6": "DFMEA",
           "M7": "Load cases and tests", "M8": "Simulation set-up"}
Kind = Literal["regulation", "standard", "producer_data", "measured_study", "field_record", "handbook",
               "oem_document", "design_study", "guide"]
STRONG = {"regulation", "standard", "producer_data", "measured_study", "field_record", "handbook"}
LEVELS = {"DIFFERS": "Differs from source", "NO_RECORD": "No record", "NONE": "No source",
          "PARTLY": "Partly backed", "BACKED": "Backed"}


class Source(Strict):
    title: str
    kind: Kind
    read: Literal["full", "part", "extract"]     # extract: seen in search results only
    link: str | None = None


class Record(Strict):
    """What outside sources say about one item. ``fit: similar`` means they cover another part or case."""
    fit: Literal["direct", "similar"] | None = None
    sources: tuple[str, ...] = ()
    says: str = ""
    gap: str = ""
    differs: str = ""                             # the pipeline does not do what the source says
    assumptions: tuple[str, ...] = ()             # entries of the requirements document behind the value

    @model_validator(mode="after")
    def is_complete(self):
        if bool(self.sources) != bool(self.fit) or bool(self.sources) != bool(self.says):
            raise ValueError("a record with sources needs fit and says, and one without has neither")
        if not self.sources and (not self.gap or self.differs):
            raise ValueError("a record without a source must state the gap, and has nothing to differ from")
        return self


class BasisFile(Strict):
    sources: dict[str, Source] = Field(default_factory=dict)
    items: dict[str, Record] = Field(default_factory=dict)
    # Items whose value the part's requirements document does not give, and why the pipeline has one. Project file only.
    not_from_document: dict[str, str] = Field(default_factory=dict)


class Item(Strict):
    """Something in the project that needs a reason."""
    id: str
    module: str
    name: str
    value: str = ""


def read_basis(project: Project) -> BasisFile:
    """The pack's records and the project's own. A project record replaces the pack's record of the same item."""
    merged = BasisFile()
    for folder in (project.family.folder, project.folder):
        path = folder / NAME
        if not path.is_file():
            continue
        file = parse(BasisFile, read_yaml(path), path)
        if repeated := sorted(merged.sources.keys() & file.sources.keys()):
            raise ConfigError(f"{path}: source '{repeated[0]}' is already in the family pack.")
        merged = BasisFile(sources={**merged.sources, **file.sources}, items={**merged.items, **file.items},
                           not_from_document={**merged.not_from_document, **file.not_from_document})
        for item_id, record in file.items.items():
            if unknown := [name for name in record.sources if name not in merged.sources]:
                raise ConfigError(f"{path}: items.{item_id}: unknown source '{unknown[0]}'.")
            if project.wording and (wrong := set(record.assumptions) - project.wording.assumptions.keys()):
                raise ConfigError(f"{path}: items.{item_id}: the requirements document has no assumption {sorted(wrong)[0]}.")
    return merged


def _entries(project: Project, name: str, key: str) -> list[dict]:
    """Entries of a content file as written, to see which ones come from the pack's library."""
    return read_yaml(project.folder / name).get(key) or []


def _number(value) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def project_items(project: Project) -> list[Item]:
    """Every item of M4 to M8 that needs a reason, read from the project itself so that a new one cannot be missed."""
    spec, sop, scoring = project.spec, project.sop, project.screening_model
    found: list[Item] = []

    def add(module: str, item_id: str, name: str, value="") -> None:
        found.append(Item(id=item_id, module=module, name=name, value=_number(value)))

    for name in spec.dfm.rules:
        rule = project.family.rules[name]
        limit = project.rule_source(name)
        unit = {"factor_t": " x t", "mm": " mm", "diameter_mm": " mm"}.get(rule.limit_is or "", "")
        add("M4", f"rule.{name}", rule.label, f"{_number(limit)}{unit}" if limit is not None else str(rule.default))
    low, high = project.material["thickness_range_mm"]
    add("M4", "limit.thickness", "Sheet thickness range", f"{low:g} to {high:g} mm")
    add("M4", "limit.envelope", "Largest size", " x ".join(_number(value) for value in project.lookup(spec.dfm.envelope.limit)) + " mm")
    add("M4", "limit.mass", "Mass limit", f"{project.mass_limit_g:g} g")

    add("M5", "screen.gates_first", "Must-have checks before any score")
    add("M5", "screen.weights", "Score weights", ", ".join(f"{name} {share:g}" for name, share in scoring["weights"].items()))
    add("M5", "screen.structural_weights", "Split of the structure weight",
        ", ".join(f"{name} {share:g}" for name, share in scoring["structural_subweights"].items()))
    add("M5", "screen.mass_headroom", "Full mass points", f"{scoring['mass_score_headroom_g']:g} g under the limit")
    add("M5", "screen.stress_points", "Full stress points", f"at 1/{100 / scoring['stress_score_full_points']:g} of the limit")
    add("M5", "screen.ranking_check", "Check that the ranking is firm")
    if mesh := scoring.get("mesh_sensitivity"):
        add("M5", "screen.mesh_sensitivity", "Second mesh near a limit",
            f"within {mesh['near_limit_fraction']:.0%}, {mesh['comparison_mesh_size_mm']:g} mm mesh")
    add("M5", "screen.coarse_model", "Coarse model for screening")
    for check in spec.screening.checks:
        add("M5", f"limit.{check.metric}", check.name, f"{check.operator} {_number(project.lookup(check.limit))} {check.unit}")

    modes = {mode.item_id: mode for mode in project.failure_modes.modes}
    for entry in _entries(project, "failure_modes.yaml", "modes"):
        if project.saved_inputs and entry["item_id"] not in modes:
            continue  # the saved references were made before this mode was added
        listed = modes[entry["item_id"]]
        add("M6", f"mode.{entry.get('from', listed.item_id)}", f"{listed.item_id} {listed.failure_mode}")
    add("M6", "dfmea.failure_mode_search", "How failure modes are found")
    add("M6", "dfmea.rating_scales", "Meaning of the ratings")
    add("M6", "dfmea.action_priority", "Action Priority")

    for case in project.requirements["load_cases"]:
        add("M7", f"load.{case['id']}", f"{case['id']} {case['name']}")
    for entry in _entries(project, "verification.yaml", "tests"):
        listed = next(test for test in project.verification.tests if test.dvp_id == entry["dvp_id"])
        add("M7", f"test.{entry.get('from', listed.dvp_id)}", f"{listed.dvp_id} {project.fill(listed.name)}")
    for row in project.lookup(project.verification.planned) if project.verification.planned else []:
        add("M7", f"plan.{row['dvp_id']}", f"{row['dvp_id']} {row['name']}")
    add("M7", "test.sample_sizes", "Number of samples")

    mesh, local = sop["mesh"], sop["mesh"]["local_refinement"]
    add("M8", "cae.element", "Element type", mesh["calculix_element_type"])
    add("M8", "cae.mesh_size", "Mesh size", f"{mesh['global_size_mm']['detailed_m8']:g} mm")
    add("M8", "cae.hole_elements", "Elements around a hole", local["hole_perimeter_min_elements"])
    add("M8", "cae.bend_elements", "Elements across a bend", local["fillet_min_elements_across_arc"])
    add("M8", "cae.thickness_elements", "Elements through the thickness", local["min_elements_through_thickness"])
    add("M8", "cae.quality", "Element quality limits",
        f"Jacobian {mesh['quality_limits']['min_jacobian_ratio']:g}, aspect ratio {mesh['quality_limits']['max_aspect_ratio']:g}")
    radii = sorted({item.clamp_radius_mm for item in spec.interfaces if item.clamp_radius_mm})
    add("M8", "cae.bolt_clamp", "Rigid clamp at each bolt", ", ".join(f"{radius:g} mm radius" for radius in radii))
    add("M8", "cae.material", "Steel data", spec.material.deck_name)
    add("M8", "cae.thickness", "Thickness used in the decks")
    if margin := (sop.get("safety_factors") or {}).get("strength_analysis_margin"):
        add("M8", "cae.strength_margin", "Strength margin", margin)
    factors = {part["check_joint_capacity_factor"] for part in (sop.get("connections") or {}).values()
               if "check_joint_capacity_factor" in part}
    if factors:
        add("M8", "cae.joint_factor", "Joint stronger than the bracket by", ", ".join(map(_number, sorted(factors))))
    return found


def level_of(record: Record | None, sources: dict[str, Source]) -> str:
    """BACKED needs a strong source that was opened and covers this very item, and no assumption behind the value."""
    if record is None:
        return "NO_RECORD"
    if record.differs:
        return "DIFFERS"
    if not record.sources:
        return "NONE"
    strong = any(sources[name].kind in STRONG and sources[name].read != "extract" for name in record.sources)
    return "BACKED" if strong and record.fit == "direct" and not record.assumptions else "PARTLY"


def basis_report(project: Project) -> dict:
    """The items of a project with their level, sources and gaps, in module order."""
    basis = read_basis(project)
    rows = []
    for item in project_items(project):
        record = basis.items.get(item.id)
        rows.append({
            **item.model_dump(), "level": level_of(record, basis.sources),
            "says": record.says if record else "",
            "gap": record.gap if record else "Nobody has recorded where this comes from.",
            "not_from_document": basis.not_from_document.get(item.id, ""),
            "differs": record.differs if record else "", "fit": record.fit if record else None,
            "assumed": [{"id": key, "basis": project.wording.assumptions[key].basis} for key in record.assumptions]
            if record and project.wording else [],
            "sources": [{"id": name, **basis.sources[name].model_dump()} for name in record.sources] if record else [],
        })
    counts = {module: {level: sum(row["module"] == module and row["level"] == level for row in rows) for level in LEVELS}
              for module in MODULES}
    return {"project": project.id, "counts": counts, "items": rows}
