"""Everything an agent may cite for one project, and nothing else."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from core.content import applies
from core.family import ROOT, read_yaml
from core.features import Feature
from core.project import Project
from modules.m7_dvp.dvp_generator import generate_dvp_from_spec
from schemas.pipeline import ConceptParameters


def _measure(name: str, value: float) -> str:
    base, _, unit = name.rpartition("_")
    place = " distance" if base in ("edge", "bend", "tool") else ""
    return f"{base.replace('_', ' ')}{place} {value:g} {'%' if unit == 'pct' else unit}"


RECALLS = ROOT / "knowledge" / "recalls.json"


def record_sha256(record: dict) -> str:
    """The parts of a public record that an acceptance covers."""
    kept = {key: record[key] for key in ("date", "component", "text", "consequence")}
    return hashlib.sha256(json.dumps(kept, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def accepted_records(project: Project) -> list[Source]:
    """Public failure records that a person accepted for this project and that have not changed since."""
    if not RECALLS.is_file():
        return []
    data = json.loads(RECALLS.read_text(encoding="utf-8"))
    if project.id not in data["projects"]:
        return []
    return [Source("public_record", key, f"{item['component']}, {item['date']}: {item['text']} {item['consequence']}")
            for key, item in data["records"].items() if (given := item["accepted"]) and given["sha256"] == record_sha256(item)]


class NoWording(ValueError):
    """The project has no requirement sentences, so there is nothing to draft from."""


# What the size of a feature means, so that a quoted figure cannot be taken for something else.
SIZE_NAMES = {"bolt_hole": "diameter", "locating_hole": "diameter", "slot": "width", "bend": "inside radius",
              "flange": "flat length", "weld": "length", "relief": "width"}


@dataclass(frozen=True)
class Source:
    kind: str
    id: str
    text: str
    assumed: bool = False                    # rests on a value the source itself calls assumed
    requirement_ids: tuple[str, ...] = ()    # for a planned test, what it verifies

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SourceBook:
    sources: dict[tuple[str, str], Source]
    requirement_ids: tuple[str, ...]
    features: frozenset[str]                 # kinds of feature and joint that the part has
    absent: tuple[str, ...] = ()             # worded in the document, but not in the pipeline's requirements file
    known_ids: frozenset[str] = field(default_factory=frozenset)

    def get(self, kind: str, source_id: str) -> Source | None:
        return self.sources.get((kind, source_id))

    def of_kind(self, kind: str) -> list[Source]:
        return [item for item in self.sources.values() if item.kind == kind]

    @classmethod
    def from_project(cls, project: Project, features: list[Feature],
                     concept: ConceptParameters | None = None) -> SourceBook:
        """Collect the requirement wording, library, part data and planned tests of one concept."""
        if project.wording is None:
            raise NoWording(f"{project.spec.name}: this project has no requirement wording, so there is nothing to draft from.")
        found: list[Source] = []
        for req_id, item in project.wording.requirements.items():
            found.append(Source("requirement", req_id, item.text,
                                assumed=bool(item.assumption_ids) or "assumed" in item.text.lower()))
        for key, item in project.wording.assumptions.items():
            found.append(Source("requirement", key, f"{item.topic}: {item.value}. Basis: {item.basis}.", assumed=True))

        kinds = {item.kind for item in features}
        kinds |= {"pressed"} if "bend_rib" in kinds else set()
        library = read_yaml(project.family.folder / "failure_modes.yaml").get("library") or {}
        for key, item in library.items():
            if item.get("needs") is None or item["needs"] in kinds:
                found.append(Source("library", key, ". ".join(
                    f"{label}: {item[name]}" for label, name in (
                        ("Failure mode", "failure_mode"), ("Cause", "failure_cause"),
                        ("Prevention", "prevention_control"), ("Detection", "detection_control"))) + "."))

        for item in features:
            measures = "".join(f", {_measure(name, value)}" for name, value in item.measures.items())
            found.append(Source("part", item.tag, f"{item.tag}: {item.kind.replace('_', ' ')}, "
                                                      f"{SIZE_NAMES.get(item.kind, 'size')} {item.size_mm:g} mm{measures}."))
        for item in project.interfaces():
            found.append(Source("part", item.id, f"{item.id}: {item.role} interface at {item.region_tag}, "
                                                 f"joined by {item.joint.replace('_', ' ')}."))
        if concept is not None:
            found.append(Source("part", "sheet", f"sheet: thickness {concept.thickness_mm:g} mm."))

        plan = generate_dvp_from_spec(project, feature_kinds=kinds)
        for item in [*plan.cae_load_cases, *plan.physical_tests]:
            samples = f" Samples: {item.sample_size}." if item.sample_size else ""
            found.append(Source("test", item.dvp_id, f"{item.name}. {item.acceptance_criterion}{samples}",
                                requirement_ids=tuple(item.req_ids)))
        for item in plan.planned_verification:
            found.append(Source("test", item.dvp_id, f"{item.name}. {item.acceptance_criterion} Samples: {item.sample_plan}.",
                                requirement_ids=tuple(item.req_ids)))

        found += accepted_records(project)
        sources = {(item.kind, item.id): item for item in found}
        if len(sources) != len(found):
            raise ValueError("Two sources have the same ID.")
        modes = [mode.item_id for mode in project.failure_modes.modes if applies(mode, kinds)]
        cases = [case["id"] for case in project.requirements["load_cases"]]
        return cls(sources, tuple(project.wording.requirements), frozenset(kinds | {item.joint for item in project.interfaces()}),
                   tuple(key for key in project.wording.requirements if key not in project.requirements["requirements"]),
                   frozenset([item.id for item in found] + modes + cases))
