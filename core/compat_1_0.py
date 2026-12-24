"""Read verification plans saved as dvp_package 1.0.0, which had six fixed metric names and no probes.

Only the seat riser was ever saved in that form. This is the one core file that knows its interface name.
"""

from __future__ import annotations

from schemas.pipeline import Probe

LOADED_INTERFACE = "track"
STANDARD = (
    ("max_von_mises_MPa", "peak_von_mises", None, "MPa"),
    ("max_displacement_mm", "displacement", "magnitude", "mm"),
    ("residual_displacement_mm", "residual_displacement", "magnitude", "mm"),
    ("first_frequency_Hz", "first_frequency", None, "Hz"),
    ("max_plastic_strain", "plastic_strain", None, "mm/mm"),
)
STIFFNESS = (("vertical_stiffness_kN_mm", "z"), ("fore_aft_stiffness_kN_mm", "x"))


def legacy_probes(case: dict | None = None) -> list[Probe]:
    """The fixed metrics as probes. With a case, stiffness is listed only where the case checks it."""
    checked = {check["metric"] for check in (case or {}).get("acceptance_checks", [])}
    probes = [Probe(name=name, kind=kind, interface=LOADED_INTERFACE if direction else None, direction=direction, unit=unit)
              for name, kind, direction, unit in STANDARD]
    return probes + [Probe(name=name, kind="stiffness", interface=LOADED_INTERFACE, direction=axis, unit="kN/mm")
                     for name, axis in STIFFNESS if case is None or name in checked]
