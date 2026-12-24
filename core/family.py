"""Load a family pack: the parameters, templates and vocabulary shared by similar brackets."""

from __future__ import annotations

import importlib
import math
from functools import lru_cache
from pathlib import Path
from typing import Callable, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[1]
FAMILIES = ROOT / "families"
IDENTITY = ("concept_id", "template_name")


class ConfigError(ValueError):
    """A project or pack file is missing, misspelled or inconsistent."""


class Strict(BaseModel):
    """Base for configuration files. An unknown key is an error, never ignored."""
    model_config = ConfigDict(extra="forbid", frozen=True)


def read_yaml(path: Path) -> dict:
    if not path.is_file():
        raise ConfigError(f"File not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path} is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must hold named fields.")
    return data


def parse(model: type[BaseModel], data: dict, source: Path):
    """Validate configuration and name the file and field of every mistake."""
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        lines = []
        for error in exc.errors():
            where = ".".join(map(str, error["loc"])) or "file"
            message = "unknown key" if error["type"] == "extra_forbidden" else error["msg"]
            lines.append(f"{where}: {message}")
        raise ConfigError(f"{source}: " + "; ".join(lines)) from exc


class Control(Strict):
    """Range and step of the slider that edits a parameter. Display only."""
    min: float
    max: float
    step: float


class Limits(Strict):
    min: float | None = None
    max: float | None = None
    above: float | None = None   # exclusive lower limit

    def problem(self, value: float, unit: str) -> str | None:
        if self.min is not None and value < self.min:
            return f"is below the minimum {self.min:g} {unit}".rstrip()
        if self.above is not None and value <= self.above:
            return f"must be more than {self.above:g} {unit}".rstrip()
        if self.max is not None and value > self.max:
            return f"is above the maximum {self.max:g} {unit}".rstrip()
        return None

    def describe(self, unit: str) -> str:
        low = f"{self.min:g}" if self.min is not None else f"above {self.above:g}" if self.above is not None else "any"
        high = f"{self.max:g}" if self.max is not None else "any"
        return f"allowed range {low} to {high} {unit}".rstrip()


class Parameter(Limits):
    label: str
    unit: str = "mm"
    default: float | None = None
    control: Control | None = None


class Template(Strict):
    label: str
    builder: str | None = None   # a function in the pack's templates.py
    sheet: dict | None = None    # or a description that core/sheet.py builds
    parameters: tuple[str, ...]
    editable: tuple[str, ...] = ()
    options: tuple[str, ...] = ()
    draft_layout: bool = False   # locating positions are provisional, so every output says so


class FamilyFile(Strict):
    id: str
    name: str
    version: str
    status: str
    approved_by: str | None
    scope: str
    parameters: dict[str, Parameter]
    templates: dict[str, Template]
    aliases: dict[str, tuple[str, ...]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def references_exist(self):
        for name, template in self.templates.items():
            if (template.builder is None) == (template.sheet is None):
                raise ValueError(f"template {name} needs either a builder or a sheet description")
            if unknown := set(template.parameters) - self.parameters.keys():
                raise ValueError(f"template {name} uses undeclared parameters {sorted(unknown)}")
            if unknown := set(template.editable) - set(template.parameters):
                raise ValueError(f"template {name} edits parameters it does not use {sorted(unknown)}")
        if unknown := self.aliases.keys() - self.parameters.keys():
            raise ValueError(f"aliases name undeclared parameters {sorted(unknown)}")
        return self


class Joint(Strict):
    clamp: bool


class InterfaceRules(Strict):
    roles: dict[str, str]
    joints: dict[str, Joint]


class CaeRecipe(Strict):
    coupling: Literal["rigid_body"]
    first_reference_node: int = Field(gt=0)
    mass_element: int = Field(gt=0)
    modes: int = Field(gt=0)


class Family:
    """One loaded pack."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.path = folder / "family.yaml"
        self.spec: FamilyFile = parse(FamilyFile, read_yaml(self.path), self.path)
        self.id = self.spec.id
        self.interface_rules: InterfaceRules = self._read(InterfaceRules, "interfaces.yaml")
        self.recipe: CaeRecipe = self._read(CaeRecipe, "cae_recipe.yaml")
        from core.features import RuleFile  # features.py builds on this module
        from core.sheet import read_sheet
        self.rules = self._read(RuleFile, "dfm_rules.yaml").rules
        self.sheets = {name: read_sheet(item.sheet, item.parameters, f"{self.path}: templates.{name}.sheet")
                       for name, item in self.spec.templates.items() if item.sheet is not None}

    def _read(self, model: type[BaseModel], name: str):
        path = self.folder / name
        return parse(model, read_yaml(path), path)

    def files(self) -> list[Path]:
        return sorted(path for path in self.folder.iterdir() if path.suffix in {".yaml", ".py"})

    def template(self, name: str) -> Template:
        if name not in self.spec.templates:
            raise ConfigError(f"Unknown template '{name}'. Family {self.id} has: {', '.join(self.spec.templates)}.")
        return self.spec.templates[name]

    def builder(self, name: str) -> Callable:
        if name in self.sheets:
            from core.sheet import sheet_builder
            return sheet_builder(self.sheets[name])
        module = importlib.import_module(f"families.{self.folder.name}.templates")
        function = self.template(name).builder
        if not hasattr(module, function):
            raise ConfigError(f"Template '{name}' names builder '{function}', which {module.__name__} does not have.")
        return getattr(module, function)

    def check(self, template: str, values: dict, limits: dict[str, Limits] | None = None) -> dict[str, float]:
        """Return the template's dimensions in declared order, or raise and name what is wrong."""
        spec, limits, checked, problems = self.template(template), limits or {}, {}, []
        if unknown := values.keys() - set(spec.parameters):
            raise ConfigError(f"Template '{template}' has no parameter {', '.join(sorted(unknown))}.")
        for name in spec.parameters:
            declared = self.spec.parameters[name]
            value = values.get(name, declared.default)
            if value is None:
                problems.append(f"{name} is missing")
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                problems.append(f"{name} must be a finite number, not {value!r}")
                continue
            for allowed in (declared, limits.get(name)):
                if allowed and (problem := allowed.problem(value, declared.unit)):
                    problems.append(f"{name} = {value:g} {declared.unit} {problem} "
                                    f"({allowed.describe(declared.unit)})")
                    break
            checked[name] = float(value)
        if problems:
            raise ConfigError("; ".join(problems))
        return checked


@lru_cache(maxsize=None)
def load_family(family_id: str, folder: Path = FAMILIES) -> Family:
    return Family(folder / family_id)


def family_of_template(template: str) -> Family:
    """Find the installed pack that declares a template."""
    packs = [load_family(path.parent.name) for path in sorted(FAMILIES.glob("*/family.yaml"))]
    for pack in packs:
        if template in pack.spec.templates:
            return pack
    known = sorted(name for pack in packs for name in pack.spec.templates)
    raise ConfigError(f"Unknown template '{template}'. Installed templates: {', '.join(known)}.")
