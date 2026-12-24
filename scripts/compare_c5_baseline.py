"""Compare a C5 run with the saved reference in baseline/c5.

    python -m scripts.compare_c5_baseline runs/<run-id>

Exit code 0 means every check matched. Mesh node numbers differ between
platforms, so mesh counts and floating-point results use a small tolerance and
the pad-support node list and mesh-quality figures are left out. Everything else
must match exactly. Solver results are compared only if the run has an M9 report.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import NamedTuple

BASELINE = Path(__file__).resolve().parents[1] / "baseline" / "c5"
CONCEPT = "C5_gusseted_L_2p8"
DECKS = ("LC1", "LC2", "LC4", "LC7", "PER_MODAL", "PER_STIFF_X", "PER_STIFF_Z", "PER_WORK")
PATH_KEYS = {"load_path_image_path", "script_path", "step_path", "mesh_file"}
RUN_KEYS = {"run_id", "created_at", "plan_sha256", "deck_manifest_sha256", "evidence_id",
            "coarse_analysis_method", "methodology_notes", "margin"}
MESH_QUALITY = {"min_jacobian", "max_aspect_ratio", "local_refinement_evidence"}


class AllowedDifference(NamedTuple):
    """One approved change from the reference. Anything else is reported as a difference."""
    file: str
    path: str
    expected: object
    reason: str


def _dvp_1_1_0() -> tuple[AllowedDifference, ...]:
    """Additions in dvp_package 1.1.0, approved with the phase 1 build plan. The expected values are written
    out in baseline/dvp_1_1_0.json, not taken from the code under test."""
    path = BASELINE.parent / "dvp_1_1_0.json"
    values = json.loads(path.read_text(encoding="utf-8"))
    return tuple(AllowedDifference("m7_dvp/dvp_package.json", where, value, values["reason"])
                 for where, value in values["additions"].items())


ALLOWED_DIFFERENCES: tuple[AllowedDifference, ...] = _dvp_1_1_0()


def _apply_allowed(name: str, reference, new, allowed: tuple[AllowedDifference, ...]) -> list[str]:
    """Copy each approved value into the reference. Report an approved change that is absent or has another value."""
    found = []
    for item in (entry for entry in allowed if entry.file == name):
        *parents, last = [int(part) if part.isdigit() else part.replace("~1", "/") for part in item.path.strip("/").split("/")]
        try:
            old_parent, new_parent = reference, new
            for part in parents:
                old_parent, new_parent = old_parent[part], new_parent[part]
            value = new_parent[last]
        except (KeyError, IndexError, TypeError):
            found.append(f"{item.path}: approved change is missing from the new run")
            continue
        if value != item.expected:
            found.append(f"{item.path}: approved value {item.expected!r}, new run {value!r}")
        old_parent[last] = value
    return found


def _differences(expected, actual, tolerance: float, where: str = "",
                 ignored: frozenset[str] | set[str] = frozenset(PATH_KEYS | RUN_KEYS | MESH_QUALITY)) -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        found = []
        for key in sorted(expected.keys() | actual.keys()):
            if key in ignored:
                continue
            if key not in expected or key not in actual:
                found.append(f"{where}/{key}: only in the {'new run' if key in actual else 'reference'}")
            else:
                found += _differences(expected[key], actual[key], tolerance, f"{where}/{key}", ignored)
        return found
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{where}: {len(expected)} items in the reference, {len(actual)} in the new run"]
        return [line for i, pair in enumerate(zip(expected, actual))
                for line in _differences(*pair, tolerance, f"{where}[{i}]", ignored)]
    if isinstance(expected, float) and isinstance(actual, (int, float)) or \
            isinstance(actual, float) and isinstance(expected, int):
        if abs(expected - actual) <= tolerance * max(abs(expected), abs(actual), 1e-12):
            return []
    elif type(expected) is type(actual) and expected == actual:
        return []
    return [f"{where}: reference {expected!r}, new run {actual!r}"]


def _deck_lines(path: Path) -> list[str]:
    """Deck text without the pad-support node numbers, which depend on the mesh."""
    lines, skipping = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("*"):
            skipping = line.replace(" ", "") == "*NSET,NSET=NSET_FLOOR_PAD_SUPPORT"
        elif skipping:
            continue
        lines.append(line)
    return lines


def compare(run: Path, baseline: Path = BASELINE,
            allowed: tuple[AllowedDifference, ...] | None = None,
            concept: str = CONCEPT) -> dict[str, list[str] | None]:
    """Return the differences for each check. None means the check was not run."""
    results: dict[str, list[str] | None] = {}
    allowed = ALLOWED_DIFFERENCES if allowed is None else allowed

    def read(name: str) -> tuple[object, object] | None:
        if not (run / name).is_file():
            results[name] = ["missing from the new run"]
            return None
        return tuple(json.loads((root / name).read_text(encoding="utf-8")) for root in (baseline, run))

    for name, tolerance in (("m4_concepts/m4_summary.json", 1e-6), ("m5_screening/screening_result.json", 5e-3),
                            (f"m6_dfmea/{concept}_dfmea.json", 0.0), ("m7_dvp/dvp_package.json", 1e-9)):
        if pair := read(name):
            results[name] = _apply_allowed(name, *pair, allowed) + _differences(*pair, tolerance)

    if pair := read("m8_cae/mesh_report.json"):
        reference, new = pair
        found = _differences({k: v for k, v in reference.items() if not k.endswith("_count")},
                             {k: v for k, v in new.items() if not k.endswith("_count")}, 0.0)
        for key in ("node_count", "element_count"):
            found += _differences(float(reference[key]), float(new[key]), 0.01, f"/{key}")
        results["m8_cae/mesh_report.json"] = found

    if pair := read("m8_cae/preflight_report.json"):
        reference, new = pair
        results["m8_cae/preflight_report.json"] = _differences(
            {key: reference[key] for key in ("passed", "failed")}, {key: new[key] for key in ("passed", "failed")}, 0.0)

    for case in DECKS:
        name = f"m8_cae/{concept}_{case}.inp"
        if not (run / name).is_file():
            results[name] = ["missing from the new run"]
            continue
        old, new = _deck_lines(baseline / name), _deck_lines(run / name)
        found = [f"line {i}: reference {a!r}, new run {b!r}" for i, (a, b) in enumerate(zip(old, new), 1) if a != b]
        if len(old) != len(new):
            found.append(f"{len(old)} lines in the reference, {len(new)} in the new run")
        results[name] = found

    report = "m9_results/m9_report.json"
    if not (run / report).is_file():
        results[report] = None
        return results
    reference, new = read(report)
    results[report] = _differences(reference, new, 0.02)
    return results


def print_results(results: dict[str, list[str] | None]) -> None:
    for name, found in results.items():
        print(f"{'NOT RUN' if found is None else 'DIFFERENT' if found else 'MATCH':<10}{name}")
        for line in (found or [])[:10]:
            print(f"            {line}")
        if found and len(found) > 10:
            print(f"            and {len(found) - 10} more")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path)
    results = compare(parser.parse_args().run)
    print_results(results)
    for reason in dict.fromkeys(item.reason for item in ALLOWED_DIFFERENCES):
        print(f"DECLARED  {reason}")
    return 1 if any(results.values()) else 0


if __name__ == "__main__":
    raise SystemExit(main())
