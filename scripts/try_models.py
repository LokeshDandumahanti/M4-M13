"""Compare local models on the DFMEA task, with the project's own failure modes hidden from them.

    python -m scripts.try_models qwen3.5-4b qwen3.5-9b --run runs/<finished run> --out runs/<new folder>

Each model drafts three times. The pass marks come from the approved phase 2 build plan. They are fixed here and
are not options. A model passes only if it reaches all four.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from core.family import read_yaml
from core.project import Project, load_project
from modules.agents.run_input import features_of
from modules.agents.runner import DraftFile, load_role, run_agent
from modules.agents.sources import SourceBook
from scripts.setup_local_model import HOME, MODELS, served

TASKS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "agent_tasks"
REPEATS = 3
MODES_NEEDED = 8           # of 10, in every repeat
SORTED_NEEDED = 10         # of 12, in every repeat
FIRST_TIME_NEEDED = 0.70   # share of lines that passed without a retry


def tasks(project: Project) -> tuple[dict, dict]:
    return (read_yaml(TASKS / f"{project.id}_modes.yaml")["modes"], read_yaml(TASKS / f"{project.id}_sorting.yaml"))


def score(draft: DraftFile, modes: dict, sorting: dict) -> dict:
    """Score one draft. A line that still needs fixing counts for nothing."""
    usable = [item for item in draft.lines if item.label != "Needs fixing"]
    found = {}
    for mode_id, mode in modes.items():
        for item in usable:
            text = item.line.failure_mode.text
            if set(mode["requirements"]) & set(item.line.requirement_ids) and all(re.search(p, text, re.I) for p in mode["says"]):
                found[mode_id] = {"line": item.line.line_id, "text": text}
                break
    with_line = {req_id for item in usable for req_id in item.line.requirement_ids}
    excused = {item.requirement_id for item in draft.no_failure_mode}
    right = [r for r in sorting["part_risk"] if r in with_line] + [r for r in sorting["paperwork"] if r in excused]
    first_time = sum(item.attempts == 1 for item in usable)
    result = {
        "status": draft.status, "problem": draft.problem, "lines": len(draft.lines), "usable_lines": len(usable),
        "modes_found": len(found), "modes": {mode_id: found.get(mode_id) for mode_id in modes},
        "sorted_right": len(right),
        "sorted_wrong": sorted(set(sorting["part_risk"] + sorting["paperwork"]) - set(right)),
        "first_time_share": round(first_time / len(draft.lines), 3) if draft.lines else 0.0,
        "unusable_batches": draft.unusable_batches,
    }
    result["pass"] = {
        "usable replies": draft.status == "COMPLETE" and draft.unusable_batches == 0,
        "modes found": result["modes_found"] >= MODES_NEEDED,
        "sorting": result["sorted_right"] >= SORTED_NEEDED,
        "first time": result["first_time_share"] >= FIRST_TIME_NEEDED,
    }
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("models", nargs="+", choices=sorted(MODELS))
    parser.add_argument("--project", default="seat_riser")
    parser.add_argument("--run", type=Path, required=True, help="Finished run that holds the concept's features")
    parser.add_argument("--out", type=Path, required=True, help="New folder")
    parser.add_argument("--home", type=Path, default=HOME, help="Folder of the runtime and models")
    args = parser.parse_args()
    if args.out.exists():
        parser.error(f"{args.out} already exists.")
    # The failure modes from when the trial and its answers were fixed. One added later would change the questions.
    project = load_project(args.project).with_saved_inputs()
    modes, sorting = tasks(project)
    book = SourceBook.from_project(project, features_of(args.run))
    asked = [r for r in book.requirement_ids
             if r in {i for mode in modes.values() for i in mode["requirements"]} | set(sorting["part_risk"] + sorting["paperwork"])]
    results: dict[str, list[dict]] = {}
    for model in args.models:
        with served(model, args.home):
            for repeat in range(1, REPEATS + 1):
                started = time.monotonic()
                draft = run_agent(load_role("dfmea"), book, args.out / model / f"repeat-{repeat}", project, asked, seed=repeat,
                                  progress=lambda text: print(f"  {text}", flush=True))
                row = {**score(draft, modes, sorting), "minutes": round((time.monotonic() - started) / 60, 1)}
                results.setdefault(model, []).append(row)
                (args.out / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
                print(f"{model} repeat {repeat}: modes {row['modes_found']}/{len(modes)}, sorted {row['sorted_right']}/12, first time "
                      f"{row['first_time_share']:.0%}, unusable groups {row['unusable_batches']}, {row['minutes']} min", flush=True)
    for model, rows in results.items():
        passed = len(rows) == REPEATS and all(all(row["pass"].values()) for row in rows)
        print(f"{'PASS' if passed else 'FAIL'}  {model}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
