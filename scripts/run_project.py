"""Run M4 to M8 for one concept of any project, the reference one by default, and optionally solve one of its cases.

    python -m scripts.run_project equipment_bracket --out runs/<name>
    python -m scripts.run_project equipment_bracket --out runs/<name> --solve EQB-DVP-02-SHOCK-Z
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from core.project import Project, load_project
from modules.m7_dvp.evidence import read_plan, solve_and_record
from modules.m9_results.assess import REPORT_PATH, assess_run, format_report
from orchestrator import run_m4_to_m8_pipeline
from schemas.pipeline import ConceptParameters
from workbench.server import refresh_manifest_artifact, write_json


def at_thickness(project: Project, concept: ConceptParameters, thickness_mm: float) -> ConceptParameters:
    """The same concept in another sheet thickness, under its own name so that results cannot be mixed up."""
    name = f"{concept.concept_id}_at_{thickness_mm:g}".replace(".", "p")
    return project.concept({**concept.model_dump(), "concept_id": name, "thickness_mm": thickness_mm})


def run(parser: argparse.ArgumentParser, args: argparse.Namespace, project: Project) -> int:
    """Build a new run, then solve the case the caller asked for. Without --solve nothing is solved."""
    cases = [case.dvp_id for case in project.load_cases.cases]
    if args.out.exists():
        parser.error(f"{args.out} already exists. Pass a new path with --out.")

    if args.solve and args.solve != "all" and args.solve not in cases:
        parser.error(f"{args.solve} is not a case of {project.spec.id}. Use one of: {', '.join(cases)}, all.")

    named = getattr(args, "concept", None)
    known = {item.concept_id: item for item in project.concepts()}
    if named and named not in known:
        parser.error(f"{named} is not a concept of {project.spec.id}. Use one of: {', '.join(known)}.")
    concepts = (list(known.values()) if getattr(args, "all_concepts", False)
                else [known[named] if named else project.reference_concept()])
    request_data = {"created_at": datetime.now(timezone.utc).isoformat(), "gated": False}
    if project.saved_inputs:
        request_data["saved_inputs"] = "Made with the inputs of the saved references. A software check, not a result for the present design."
        print(f"SAVED INPUTS: {request_data['saved_inputs']}")
    if thickness := getattr(args, "assume_thickness", None):
        if len(concepts) > 1:
            parser.error("--assume-thickness needs one concept. Use it with --concept.")
        nominal = concepts[0]
        concepts = [at_thickness(project, nominal, thickness)]
        request_data["assumption"] = (f"{nominal.concept_id} modelled at {thickness:g} mm instead of its nominal "
                                      f"{nominal.thickness_mm:g} mm. This thickness is an assumption, not an approved tolerance.")
        print(f"ASSUMPTION: {request_data['assumption']}")
    if lines := getattr(args, "with_approved", None):
        try:
            project = project.with_approved(lines)
        except (ValueError, OSError) as error:
            parser.error(str(error))
        print(f"Approved lines: {', '.join(item.line.line_id for item in project.approved.lines)} from {lines}")
    run_m4_to_m8_pipeline(run_dir=args.out, concept_parameters=concepts, project=project)
    request = args.out / "workbench_request.json"
    write_json(request, request_data)
    refresh_manifest_artifact(args.out, request)

    if args.solve:
        plan, _ = read_plan(args.out)
        activities = ([case["dvp_id"] for case in plan["cae_load_cases"]] if args.solve == "all" else [args.solve])
        completed = True
        for activity in activities:
            started_case = datetime.now(timezone.utc)
            record = solve_and_record(args.out, activity, allow_exploratory=True, timeout_s=3600,
                                      fast=getattr(args, "fast", False))
            for name in [record["file"], *record.get("output_files", [])]:
                refresh_manifest_artifact(args.out, args.out / name)
            seconds = (datetime.now(timezone.utc) - started_case).total_seconds()
            print(f"{activity}: {record['outcome']} in {seconds:.0f} s -> {args.out / record['file']}", flush=True)
            completed &= bool((record.get("solver_result") or {}).get("completed"))
        report = assess_run(args.out)
        refresh_manifest_artifact(args.out, args.out / REPORT_PATH)
        print(format_report(report))
        return 0 if completed else 1
    return 0



def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", help="Folder name under projects/")
    parser.add_argument("--out", type=Path, required=True, help="New run directory")
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--concept", metavar="ID", help="Run this concept instead of the reference one")
    which.add_argument("--all-concepts", action="store_true",
                       help="Screen every concept, and take the one M5 recommends through M6 to M8")
    parser.add_argument("--assume-thickness", type=float, metavar="MM",
                        help="Model the concept in this sheet thickness, as a recorded assumption")
    parser.add_argument("--with-approved", type=Path, metavar="FILE",
                        help="Add the drafted failure modes and tests that an engineer approved, from projects/<id>/approved/")
    parser.add_argument("--solve", metavar="CASE",
                        help="Run one nominal, exploratory case, or all of them, with the installed CalculiX "
                             "executable, then write the M9 report")
    parser.add_argument("--fast", action="store_true",
                        help="Solve with PARDISO, and load elastic decks in one increment. The run keeps a copy of each "
                             "deck as solved")
    parser.add_argument("--saved-inputs", action="store_true",
                        help="Use the inputs that the saved results in baseline/ were made with. This checks the software, "
                             "and is not a result for the present design")
    args = parser.parse_args()
    project = load_project(args.project)
    return run(parser, args, project.with_saved_inputs() if args.saved_inputs else project)


if __name__ == "__main__":
    raise SystemExit(main())
