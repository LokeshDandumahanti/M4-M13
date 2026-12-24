from __future__ import annotations

import math
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .tolerance_chain import BendModel


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class Variable(Strict):
    low: float
    high: float

    @model_validator(mode='after')
    def ordered(self):
        if self.low >= self.high:
            raise ValueError('Variable low must be below high.')
        return self


class Optimisation(Strict):
    variables: dict[str, Variable] = Field(default_factory=dict, max_length=5)
    samples: int = Field(default=40, ge=4, le=128)
    validation_folds: int = Field(default=5, ge=2, le=10)
    sheet_thickness_tolerance_mm: float = Field(default=0.35, ge=0, le=1)
    robust_endpoints: bool = True
    study_profile: Literal['custom','report_c7b'] = 'custom'
    seed: int = 42
    objective: Literal['mass', 'cost'] = 'mass'
    material_cost_per_kg: float | None = Field(default=None, gt=0)
    conversion_cost_per_part: float | None = Field(default=None, ge=0)
    cost_reference: str = ''
    structural: bool = True
    confirm_full_fea: bool = False
    thickness_sigma_mm: float | None = Field(default=None, gt=0)
    yield_sigma_MPa: float | None = Field(default=None, gt=0)
    robustness_samples: int = Field(default=2000, ge=100, le=100000)


class Shop(Strict):
    reference: str = ''
    k_factor: float | None = Field(default=None, gt=0, le=0.5)
    stock_sheet_mm: tuple[float, float] | None = None
    springback_deg: float | None = Field(default=None, ge=0, lt=30)
    formability_reference: str = ''
    process_deviation_reference: str = ''
    springback_method: Literal['measured','elastic_plastic','report_gardiner'] = 'report_gardiner'
    springback_reference: str = ''
    fix_search_enabled: bool = True
    fix_search_budget: int = Field(default=24, ge=1, le=80)

    @model_validator(mode='after')
    def stock_positive(self):
        if self.stock_sheet_mm and min(self.stock_sheet_mm) <= 0:
            raise ValueError('Stock sheet dimensions must be positive.')
        return self


class MatingPart(Strict):
    file: str
    reference: str = Field(min_length=1)


class Fastener(Strict):
    reference: str = Field(min_length=1)
    tool_radius_mm: float = Field(gt=0)
    tool_reach_mm: float = Field(gt=0)
    approach: Literal[-1, 1] = 1
    torque_Nm: float | None = Field(default=None, gt=0)
    weld_reference: str = ''


class Assembly(Strict):
    reference: str = ''
    mating_parts: list[MatingPart] = Field(default_factory=list, max_length=12)
    fasteners: dict[str, Fastener] = Field(default_factory=dict)
    mistake_proofing_reference: str = ''
    orientation_checks: bool = True
    locating_pin_diameter_mm: float | None = Field(default=None, gt=0)
    locating_pin_reference: str = ''
    slot_lengths_mm: dict[str,float] = Field(default_factory=dict)
    slot_axes: dict[str,tuple[float,float,float]] = Field(default_factory=dict)
    same_part_left_right: bool = False
    interchangeability_reference: str = ''


class Narration(Strict):
    enabled: bool = False
    model: str = 'deepseek-r1:7b'
    timeout_s: float = Field(default=20, gt=0, le=120)


class HoleStack(Strict):
    tag: str
    mate_centre_mm: tuple[float, float, float]
    bracket_sigma_mm: float = Field(gt=0)
    mate_sigma_mm: float = Field(gt=0)
    minimum_hole_diameter_mm: float = Field(gt=0)
    maximum_bolt_diameter_mm: float = Field(gt=0)
    reference: str = Field(min_length=1)
    minimum_slot_length_mm: float | None = Field(default=None, gt=0)
    slot_axis: tuple[float, float, float] | None = None

    @model_validator(mode='after')
    def slot_inputs_together(self):
        if (self.minimum_slot_length_mm is None) != (self.slot_axis is None):
            raise ValueError('A slot stack needs both minimum_slot_length_mm and slot_axis.')
        if self.minimum_slot_length_mm is not None and self.minimum_slot_length_mm < self.minimum_hole_diameter_mm:
            raise ValueError('Slot overall length must be at least its width.')
        if self.slot_axis is not None and sum(v*v for v in self.slot_axis)<1e-12:
            raise ValueError('Slot axis cannot be zero.')
        return self


class Drawing(Strict):
    number: str = 'VAIPER-DRAFT'
    revision: str = 'A'
    material: str = ''
    coating: str = ''
    interface_reference: str = ''
    capability_reference: str = ''
    datum_reference: str = ''
    datums: dict[str, str] = Field(default_factory=dict)
    stacks: list[HoleStack] = Field(default_factory=list, max_length=24)
    samples: int = Field(default=10000, ge=1000, le=200000)
    seed: int = 42
    minimum_assembly_probability: float = Field(default=0.9973, gt=0, le=1)
    general_tolerance_mm: float | None = Field(default=None, gt=0)
    position_tolerance_mm: float | None = Field(default=None, gt=0)
    tolerance_reference: str = ''
    bracket_datum_sigma_mm: float = Field(default=0, ge=0)
    mate_datum_sigma_mm: float = Field(default=0, ge=0)
    relative_rotation_sigma_deg: float = Field(default=0, ge=0, le=5)
    bend_model: BendModel = Field(default_factory=BendModel)

    @model_validator(mode='after')
    def unique_stacks(self):
        tags=[s.tag for s in self.stacks]
        if len(tags)!=len(set(tags)):
            raise ValueError('Each CAD feature must appear only once in the tolerance stack.')
        return self


class Settings(Strict):
    optimisation: Optimisation = Field(default_factory=Optimisation)
    shop: Shop = Field(default_factory=Shop)
    assembly: Assembly = Field(default_factory=Assembly)
    drawing: Drawing = Field(default_factory=Drawing)
    narration: Narration = Field(default_factory=Narration)
    approved_parameter_changes: dict[str, float] = Field(default_factory=dict)
    change_engineer: str = ''
    change_reference: str = ''

    @model_validator(mode='after')
    def changes_need_review(self):
        if self.approved_parameter_changes and not (self.change_engineer.strip() and self.change_reference.strip()):
            raise ValueError('Parameter corrections need an engineer and approval reference.')
        if not all(math.isfinite(x) for x in self.approved_parameter_changes.values()):
            raise ValueError('Parameter corrections must be finite.')
        return self
