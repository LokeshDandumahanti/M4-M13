"""Let an agent on this computer draft lines for a person to review. A draft changes no run and approves nothing.

    python -m scripts.draft dfmea seat_riser --run runs/<finished run> --out runs/drafts/<new name> --model qwen3.5-4b
    python -m scripts.draft tests seat_riser --out runs/drafts/<the same name> --model qwen3.5-4b

Review the lines in the workbench, under Drafts.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from contextlib import nullcontext
from pathlib import Path

from core.project import Project, load_project
from modules.agents.coverage import coverage, gaps, supplier_questions
from modules.agents.model_client import ModelUnavailable, ask_json
from modules.agents.review import book_of_draft, write_part
from modules.agents.run_input import concept_of, features_of
from modules.agents.runner import DraftFile, load_role, run_agent
from modules.agents.sources import NoWording, SourceBook
from modules.agents.test_plan import draft_tests
from scripts.setup_local_model import HOME, MODELS, served


def draft_dfmea(project: Project, run: Path, out: Path, *, ask=ask_json, progress=print) -> tuple[DraftFile, dict]:
    """Draft failure modes for the requirements that have none. Existing failure modes are kept as they are."""
    concept_id, features = concept_of(run), features_of(run)
    concept = {item.concept_id: item for item in project.concepts()}.get(concept_id)
    book = SourceBook.from_project(project, features, concept)
    out.mkdir(parents=True, exist_ok=True)
    write_part(out, run, concept_id, features, concept)
    draft = run_agent(load_role("dfmea"), book, out, project, gaps(project, book), ask=ask, progress=progress)
    report = {"run": run.name, "concept": concept_id, "status": draft.status, "requirements": coverage(project, book, draft),
              "supplier_questions": supplier_questions(draft)}
    (out / "coverage.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return draft, report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=["dfmea", "tests"])
    parser.add_argument("project", help="Folder name under projects/")
    parser.add_argument("--run", type=Path, help="Finished run to draft failure modes for. It is read, not changed")
    parser.add_argument("--out", type=Path, required=True, help="New folder for a DFMEA draft, or the folder of the draft that the tests are for")
    parser.add_argument("--model", choices=sorted(MODELS), help="Start this installed model. Without it, one must be running")
    parser.add_argument("--home", type=Path, default=HOME, help="Folder of the runtime and models")
    args = parser.parse_args()
    if args.what == "dfmea":
        if args.run is None:
            parser.error("Pass the finished run with --run.")
        if args.out.exists():
            parser.error(f"{args.out} already exists. Pass a new folder with --out.")
        if args.run.resolve() in args.out.resolve().parents:
            parser.error("Keep the draft outside the run, so that the run stays as it is.")
    elif args.run is not None or not (args.out / "dfmea_draft.json").is_file():
        parser.error("Tests need the folder of a DFMEA draft in --out, and no --run.")
    project, report = load_project(args.project), None
    try:
        with served(args.model, args.home) if args.model else nullcontext():
            if args.what == "dfmea":
                draft, report = draft_dfmea(project, args.run, args.out)
            else:
                draft = draft_tests(load_role("test_plan"), book_of_draft(args.out, project), args.out, project,
                                    args.out / "dfmea_draft.json", progress=print)
    except (NoWording, ModelUnavailable, ValueError, OSError) as error:
        parser.error(str(error))
    labels = Counter(item.label for item in draft.lines)
    print(f"{draft.status}. {draft.problem}".strip())
    print("Lines: " + ", ".join(f"{count} {name}" for name, count in labels.items()))
    if report:
        states = Counter(item["state"] for item in report["requirements"].values())
        print("Requirements: " + ", ".join(f"{count} {name}" for name, count in states.items()))
    for item in draft.findings:
        print(f"OPEN  {item.where}: {item.message}")
    print(f"Nothing is approved. The draft is in {args.out}")
    return 0 if draft.status == "COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
