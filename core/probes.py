"""Read solver results by the names a verification plan gives them."""

from __future__ import annotations

from core.compat_1_0 import legacy_probes
from schemas.pipeline import AcceptanceCheck, Interface, Probe

AXES = {"x": 0, "y": 1, "z": 2}


def probes_of(case: dict) -> list[Probe]:
    """Probes of a saved case. A 1.0.0 case has none, so its fixed metric names are used."""
    saved = case.get("probes")
    return [Probe.model_validate(item) for item in saved] if saved else legacy_probes(case)


def check_probes(case_id: str, probes: list[Probe], checks: list[AcceptanceCheck], interfaces: list[Interface],
                 load_target_tag: str) -> None:
    """Refuse a plan whose probes cannot be read from its own deck."""
    by_name = {probe.name: probe for probe in probes}
    if len(by_name) != len(probes):
        raise ValueError(f"{case_id}: two probes have the same name.")
    loaded = {item.id: item for item in interfaces}
    for probe in probes:
        if probe.interface is None:
            continue
        if probe.interface not in loaded:
            raise ValueError(f"{case_id}: probe '{probe.name}' reads unknown interface '{probe.interface}'.")
        if loaded[probe.interface].region_tag != load_target_tag:
            raise ValueError(f"{case_id}: probe '{probe.name}' must read the interface that carries the load.")
    for check in checks:
        if check.metric not in by_name:
            raise ValueError(f"{case_id}: acceptance check '{check.metric}' names no probe of this case.")
        if check.unit != by_name[check.metric].unit:
            raise ValueError(f"{case_id}: check '{check.metric}' is in {check.unit}, its probe in {by_name[check.metric].unit}.")


def loaded_set(probes: list[Probe]) -> str | None:
    """Node set whose printed displacement the probes read."""
    return next((f"NSET_{probe.interface.upper()}_REF" for probe in probes if probe.interface), None)


def read_probe(probe: Probe, *, frequencies_hz=(), displacement_mm=None, residual_displacement_mm=None,
               max_von_mises_MPa=None, max_plastic_strain=None, force_vector_N=None) -> float | None:
    """Return one value, or None when the solver output does not hold it."""
    if probe.kind == "peak_von_mises":
        return max_von_mises_MPa
    if probe.kind == "plastic_strain":
        return max_plastic_strain
    if probe.kind == "first_frequency":
        return frequencies_hz[0] if frequencies_hz else None
    if probe.kind == "residual_displacement":
        return residual_displacement_mm
    if not displacement_mm:
        return None
    if probe.direction == "magnitude":
        return sum(value * value for value in displacement_mm) ** 0.5
    moved = displacement_mm[AXES[probe.direction]]
    if probe.kind == "displacement":
        return moved
    force = force_vector_N[AXES[probe.direction]] if force_vector_N else 0.0
    # Without a force along this axis there is no stiffness to report.
    return abs(force / moved) / 1000.0 if force and abs(moved) > 1e-12 else None


def residual_names(case: dict | None) -> set[str]:
    """Names of the probes that measure what is left after the load is removed."""
    return {probe.name for probe in probes_of(case or {}) if probe.kind == "residual_displacement"}
