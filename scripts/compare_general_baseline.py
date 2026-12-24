"""Compare all five seat riser concepts and one C5 run with baseline/general.

    python -m scripts.compare_general_baseline runs/<c5-run-id>
    python -m scripts.compare_general_baseline runs/<c5-run-id> --write
    python -m scripts.compare_general_baseline runs/<c6-run-id> --c6

This covers what compare_c5_baseline leaves out: M4 and M5 results and DFMEA
text for C1 to C5, and hashes of the C5 mesh, node sets, decks, DFMEA table,
RTM and load-path image. Mesh hashes are only comparable on the platform that
wrote the reference. ``--write`` replaces the reference. Use it only when a
change has been approved. ``baseline/general/decisions.json`` lists changes that the
engineer decided on, with their exact new values. ``--c6`` compares one C6 run with
baseline/c6 instead, and needs a run made with ``--all-concepts --saved-inputs``. Exit code 0 means everything matched.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from core.project import load_project
from modules.m4_concepts.templates import generate_concept
from modules.m5_screening.screener import screen_concepts
from modules.m6_dfmea.dfmea_generator import generate_dfmea
from scripts.compare_c5_baseline import (CONCEPT, DECKS, PATH_KEYS, AllowedDifference, _apply_allowed, _differences,
                                         compare, print_results)

BASELINE = Path(__file__).resolve().parents[1] / "baseline" / "general"
C6_BASELINE = BASELINE.parent / "c6"
C6_CONCEPT = "C6_located_L_3p0"
CONCEPTS_FILE = "concepts.json"
RUN_FILE = "c5_run_files.json"
C6_RUN_FILE = "c6_run_files.json"
DECISIONS_FILE = "decisions.json"
# The coarse M5 first mode repeats to about 2e-6 from run to run, because its solver starts from a random vector
# in the reference. Everything else is compared at 1e-6, and a pass or fail must always be identical.
SCREENING_TOLERANCE = 1e-5


def run_files(concept: str = CONCEPT) -> tuple[str, ...]:
    return ("m4_concepts/load_path.png", f"m6_dfmea/{concept}_dfmea.csv", f"m6_dfmea/{concept}_dfmea.json",
            f"m6_dfmea/{concept}_dfmea_method.json", "m7_dvp/rtm_v1.sdoc",
            f"m8_cae/{concept}_mesh.inp", f"m8_cae/{concept}_sets.inp",
            *(f"m8_cae/{concept}_{case}.inp" for case in DECKS))


def c6_reference_files() -> tuple[str, ...]:
    """Files kept whole in baseline/c6. The mesh and node sets are kept as hashes only, because of their size."""
    return ("m4_concepts/m4_summary.json", "m5_screening/screening_result.json",
            f"m6_dfmea/{C6_CONCEPT}_dfmea.json", "m7_dvp/dvp_package.json", "m8_cae/mesh_report.json",
            "m8_cae/preflight_report.json", *(f"m8_cae/{C6_CONCEPT}_{case}.inp" for case in DECKS),
            "m9_results/m9_report.json")


def snapshot_concepts(only: set[str] | None = None) -> dict:
    """Build, check, screen and draft the DFMEA for the default concepts, or only for those named."""
    with TemporaryDirectory() as directory:
        out = Path(directory)
        # Changes made after the reference was saved have their own tests.
        project = load_project().without_locator_gate().with_saved_inputs()
        built = [generate_concept(params, out_dir=out, project=project) for params in project.concepts()
                 if only is None or params.concept_id in only]
        screening = screen_concepts(built, out_dir=out / "m5", project=project)
        return json.loads(json.dumps({
            "m4": [{"artifact": artifact.model_dump(exclude=PATH_KEYS), "dfm": dfm.model_dump()}
                   for artifact, dfm in built],
            "m5": screening.model_dump(),
            "m6": {artifact.parameters.concept_id: [row.model_dump() for row in generate_dfmea(artifact, project=project)]
                   for artifact, _ in built},
        }))


def _content_hash(path: Path) -> str:
    """Hash image pixels, or text without its platform-specific line endings."""
    data = Image.open(path).tobytes() if path.suffix == ".png" else path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def snapshot_run(run: Path, concept: str = CONCEPT) -> dict:
    """Hash the files of a run and keep its mesh report. A missing file is recorded as None."""
    report = run / "m8_cae" / "mesh_report.json"
    mesh = json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None
    if mesh:
        mesh.pop("mesh_file")
    return {"platform": platform.system(), "mesh_report": mesh,
            "sha256": {name: _content_hash(run / name) if (run / name).is_file() else None
                       for name in run_files(concept)}}


def _by_concept(snapshot: dict) -> dict:
    """Key the results by concept, so that a change in ranking does not hide which concept changed."""
    screening = {key: value for key, value in snapshot["m5"].items() if key != "scores"}
    scores = snapshot["m5"]["scores"]
    return {"m4": {item["artifact"]["parameters"]["concept_id"]: item for item in snapshot["m4"]},
            "m5": {**screening, "ranking": [item["concept_id"] for item in scores],
                   "scores": {item["concept_id"]: item for item in scores}},
            "m6": snapshot["m6"]}


def decided_differences(baseline: Path = BASELINE) -> tuple[AllowedDifference, ...]:
    """Changes the engineer decided after the reference was saved. The reference file itself stays as it was."""
    path = baseline / DECISIONS_FILE
    decisions = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    return tuple(AllowedDifference(item.get("file", CONCEPTS_FILE), where, value, item["reason"])
                 for item in decisions for where, value in item["values"].items())


def reference_ids(baseline: Path = BASELINE) -> set[str]:
    """Concepts in the reference. One added later is not compared, and must not change the others."""
    saved = json.loads((baseline / CONCEPTS_FILE).read_text(encoding="utf-8"))
    return {item["artifact"]["parameters"]["concept_id"] for item in saved["m4"]}


def compare_concepts(new: dict, baseline: Path = BASELINE,
                     allowed: tuple[AllowedDifference, ...] | None = None) -> list[str]:
    allowed = decided_differences(baseline) if allowed is None else allowed
    reference = _by_concept(json.loads((baseline / CONCEPTS_FILE).read_text(encoding="utf-8")))
    new = _by_concept(new)
    found = _apply_allowed(CONCEPTS_FILE, reference, new, allowed)
    for module, tolerance in (("m4", 1e-6), ("m5", SCREENING_TOLERANCE), ("m6", 1e-6)):
        found += _differences(reference[module], new[module], tolerance, f"/{module}", ignored=frozenset())
    return found


def compare_run(new: dict, baseline: Path = BASELINE, name: str = RUN_FILE) -> list[str]:
    reference = json.loads((baseline / name).read_text(encoding="utf-8"))
    missing = [f"{file}: missing from the new run" for file, digest in new["sha256"].items() if digest is None]
    return missing or [*_apply_allowed(name, reference, new, decided_differences(baseline)),
                       *_differences(reference, new, 0.0, ignored=frozenset())]


def compare_c6(run: Path, baseline: Path = C6_BASELINE) -> dict[str, list[str] | None]:
    """Compare a C6 run with its reference. A run without solves leaves the M9 report as not run."""
    return {**compare(run, baseline, allowed=(), concept=C6_CONCEPT),
            "file hashes": compare_run(snapshot_run(run, C6_CONCEPT), baseline, C6_RUN_FILE)}


def write_c6(run: Path, baseline: Path = C6_BASELINE) -> None:
    """Save a solved C6 run as the reference."""
    snapshot = snapshot_run(run, C6_CONCEPT)
    names = c6_reference_files()
    if missing := [name for name in (*names, *snapshot["sha256"]) if not (run / name).is_file()]:
        raise ValueError(f"The run is incomplete: {sorted(set(missing))}")
    for name in names:
        (baseline / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run / name, baseline / name)
    (baseline / C6_RUN_FILE).write_text(json.dumps(snapshot, indent=1) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path, help="C5 run directory, or a C6 one with --c6")
    parser.add_argument("--write", action="store_true", help="Replace the reference with these results")
    parser.add_argument("--c6", action="store_true", help="Compare one C6 run with baseline/c6")
    args = parser.parse_args()
    if args.c6:
        if args.write:
            try:
                write_c6(args.run)
            except ValueError as error:
                parser.error(str(error))
            print(f"Wrote {C6_BASELINE}")
            return 0
        results = compare_c6(args.run)
        print_results(results)
        return int(any(results.values()))
    concepts, run = snapshot_concepts(None if args.write else reference_ids()), snapshot_run(args.run)
    if args.write:
        if missing := [name for name, digest in run["sha256"].items() if digest is None]:
            parser.error(f"The run is incomplete: {missing}")
        BASELINE.mkdir(parents=True, exist_ok=True)
        for name, content in ((CONCEPTS_FILE, concepts), (RUN_FILE, run)):
            (BASELINE / name).write_text(json.dumps(content, indent=1) + "\n", encoding="utf-8", newline="\n")
            print(f"Wrote {BASELINE / name}")
        return 0
    failed = False
    for label, found in (("C1 to C5 concepts", compare_concepts(concepts)), ("C5 run files", compare_run(run))):
        failed |= bool(found)
        print(f"{'DIFFERENT' if found else 'MATCH':<10}{label}")
        for line in found[:20]:
            print(f"            {line}")
        if len(found) > 20:
            print(f"            and {len(found) - 20} more")
    for reason in dict.fromkeys(item.reason for item in decided_differences()):
        print(f"DECIDED   {reason}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
