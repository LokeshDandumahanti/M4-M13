"""Repeat the linear and modal cases of a finished run on another mesh size, to see how much the results depend on the mesh.

    python -m scripts.mesh_check runs/<name> --size 1.3

It compares numbers only. Pass or fail comes from the M9 report. It needs CalculiX, and changes nothing in the run except the new file mesh_check/<size>.json. Ask before solving.
"""

from __future__ import annotations

import argparse
import copy
import json
import time
from pathlib import Path

from core.features import read_holes
from core.probes import probes_of
from core.project import Project, run_project
from modules.m7_dvp.dvp_generator import DvpPackage
from modules.m7_dvp.evidence import fast_settings
from modules.m8_cae_prep.ccx_runner import run_calculix_deck
from modules.m8_cae_prep.deck_builder import build_calculix_deck
from modules.m8_cae_prep.mesher import mesh_step_for_calculix
from schemas.pipeline import ConceptArtifact


def at_size(project: Project, size_mm: float) -> Project:
    """The project with this element size everywhere. The other mesh rules stay as they are."""
    sop = copy.deepcopy(project.sop)
    sop["mesh"]["global_size_mm"]["detailed_m8"] = size_mm
    sop["mesh"]["local_refinement"]["min_elements_through_thickness"] = 1

    class Resized(type(project)):
        @property
        def sop(self) -> dict:
            return copy.deepcopy(sop)

    other = copy.copy(project)
    other.__class__ = Resized
    return other


def check(run: Path, size_mm: float) -> dict:
    project = at_size(run_project(run), size_mm)
    concept_id = json.loads((run / "m8_cae" / "mesh_report.json").read_text(encoding="utf-8"))["concept_id"]
    metadata = json.loads((run / "m4_concepts" / f"{concept_id}_metadata.json").read_text(encoding="utf-8"))
    artifact = ConceptArtifact.model_validate(metadata)
    plan = DvpPackage.model_validate_json((run / "m7_dvp" / "dvp_package.json").read_text(encoding="utf-8"))
    out = run / "mesh_check" / f"{size_mm:g}mm"
    mesh, sets, report = mesh_step_for_calculix(
        concept_id, Path(artifact.step_path), artifact.tagged_regions, out, project=project,
        holes=read_holes(run / "m4_concepts" / f"{concept_id}_features.json"),
        sheet_thickness_mm=artifact.parameters.thickness_mm, inside_bend_radius_mm=artifact.parameters.inside_bend_radius_mm)
    result = {"size_mm": size_mm, "nodes": report.node_count, "elements": report.element_count,
              "local": report.local_refinement_evidence, "cases": {}}
    print(f"{size_mm:g} mm: {report.node_count} nodes", flush=True)
    for case in plan.cae_load_cases:
        if case.analysis_type == "nonlinear_static":
            continue
        deck = out / f"{concept_id}_{case.load_case_id}.inp"
        build_calculix_deck(case, concept_id, mesh, sets, artifact.tagged_regions, report, deck, project=project)
        deck.write_text(fast_settings(deck.read_text(encoding="utf-8"))[0], encoding="utf-8")
        started = time.monotonic()
        solved = run_calculix_deck(deck, timeout_s=1800, acceptance_checks=case.acceptance_checks,
                                   force_vector_N=case.force_vector_N, allow_unvalidated_material=True,
                                   probes=probes_of(case.model_dump()))
        result["cases"][case.load_case_id] = {
            "completed": solved.completed, "message": solved.message, "frequencies_hz": solved.eigenvalues_hz[:3],
            "displacement_mm": solved.displacement_vector_mm, "max_von_mises_MPa": solved.max_von_mises_MPa}
        print(f"  {case.load_case_id}: completed={solved.completed} in {time.monotonic() - started:.0f} s", flush=True)
        (run / "mesh_check" / f"{size_mm:g}mm.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path)
    parser.add_argument("--size", type=float, required=True, help="Element size in mm")
    args = parser.parse_args()
    if (args.run / "mesh_check" / f"{args.size:g}mm").exists():
        parser.error("This size was already checked in this run.")
    result = check(args.run, args.size)
    return 0 if all(case["completed"] for case in result["cases"].values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
