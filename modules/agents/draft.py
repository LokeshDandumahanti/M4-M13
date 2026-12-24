"""The shape of a drafted line. There is no field for a rating, a priority, a result or an approval."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.content import FeatureKind
from core.family import Strict

SourceKind = Literal["requirement", "library", "part", "test", "public_record", "engineer", "none"]


class Claim(Strict):
    """One statement and the words that support it. ``none`` means nothing supports it, so it is an assumption."""
    text: str = Field(min_length=3, max_length=400)
    source_kind: SourceKind
    source_id: str = ""
    quote: str = Field(default="", max_length=600)


class DfmeaLine(Strict):
    """One failure mode. ``test_id`` names a planned test that would catch it, or is empty if a new one is needed."""
    line_id: str = Field(pattern=r"^AI-DFMEA-\d{2,}$")
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    library_id: str | None = None
    feature: FeatureKind | None = None
    function: Claim
    failure_mode: Claim
    failure_effect: Claim
    failure_cause: Claim
    cause_kind: Literal["design", "process"]
    prevention: Claim
    detection: Claim
    test_id: str | None = None


class TestLine(Strict):
    """How one failure mode is caught: by a planned test, or by a new one. A missing limit means none is agreed."""
    __test__ = False   # not a test case, whatever a test runner makes of the name
    line_id: str = Field(pattern=r"^AI-DVP-\d{2,}$")
    failure_line_id: str
    requirement_ids: tuple[str, ...] = Field(min_length=1)
    existing_test_id: str | None = None
    purpose: Claim
    name: str = Field(default="", max_length=120)
    method: Literal["physical_test", "analysis", "inspection"] | None = None
    setup: Claim | None = None
    measurement: Claim | None = None
    limit: Claim | None = None
    samples: Claim | None = None


class NoFailureMode(Strict):
    """Why a requirement needs no new failure mode."""
    requirement_id: str
    kind: Literal["document", "management", "covered", "other"]
    reason: str = Field(min_length=10, max_length=400)
    covered_by: str | None = None


Line = DfmeaLine | TestLine


def claims(line: Line) -> dict[str, Claim]:
    """The claims of a line by field name."""
    return {name: value for name in type(line).model_fields if isinstance(value := getattr(line, name), Claim)}
