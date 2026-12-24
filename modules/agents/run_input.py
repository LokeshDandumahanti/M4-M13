"""What an agent reads from a finished run. It never writes there."""

from __future__ import annotations

import json
from pathlib import Path

from core.features import Feature


def concept_of(run: Path) -> str:
    """The concept that the run took through M6 to M8."""
    path = run / "m5_screening" / "screening_result.json"
    if not path.is_file():
        raise ValueError(f"{run} has no screening result. Finish the run first.")
    result = json.loads(path.read_text(encoding="utf-8"))
    return result.get("selected_concept_id") or result["recommended_concept_id"]


def features_of(run: Path) -> list[Feature]:
    """Features that the run's concept reported."""
    return read_run_features(run / "m4_concepts", concept_of(run))


def read_run_features(folder: Path, concept_id: str) -> list[Feature]:
    path = folder / f"{concept_id}_features.json"
    if not path.is_file():
        raise ValueError(f"{path} is missing. The concept reported no features.")
    return [Feature.model_validate(item) for item in json.loads(path.read_text(encoding="utf-8"))["features"]]
