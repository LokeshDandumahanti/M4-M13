"""Write the DFMEA priority table and a project's starting ratings as a Markdown page to check by eye.

    uv run --no-sync python -m scripts.export_priority_table
"""

from __future__ import annotations

from pathlib import Path

from core.project import Project, load_project
from modules.m6_dfmea.priority_table import DETECTION, TABLE, published_priority

PAGE = Path("docs/general/DFMEA_PRIORITY_TABLE.md")
# A third copy, from fmearatings.com, that disagrees. Rows are detection 1, 2-4, 5-6, 7-10. Letters are occurrence 1, 2-3, 4-5, 6-7, 8-10.
THIRD_COPY = {
    (9, 10): ("LLHHH", "LLHHH", "MMHHH", "MMHHH"),
    (7, 8): ("LLMMM", "LLHHH", "LMHHH", "LMHHH"),
    (4, 6): ("LLLMM", "LLLMM", "LLLHH", "LLMHH"),
    (2, 3): ("LLLLL", "LLLLM", "LLLLM", "LLLLM"),
    (1, 1): ("LLLLL", "LLLLM", "LLLLM", "LLLLM"),
}
OCCURRENCE = ((1, 1), (2, 3), (4, 5), (6, 7), (8, 10))
NAMES = {"H": "High", "M": "Medium", "L": "Low"}


def _span(low: int, high: int) -> str:
    return str(low) if low == high else f"{low} to {high}"


def third_copy(severity: int, occurrence: int, detection: int) -> str:
    rows = next(value for (low, high), value in THIRD_COPY.items() if low <= severity <= high)
    bands = tuple(reversed(DETECTION))
    row = next(index for index, (low, high) in enumerate(bands) if low <= detection <= high)
    return rows[row][next(index for index, (low, high) in enumerate(OCCURRENCE) if low <= occurrence <= high)]


def _disagreements() -> list[str]:
    lines = []
    for severity in THIRD_COPY:
        for occurrence in reversed(OCCURRENCE):
            for detection in DETECTION:
                ours = published_priority(severity[0], occurrence[0], detection[0])
                theirs = third_copy(severity[0], occurrence[0], detection[0])
                if ours != theirs:
                    lines.append(f"| {_span(*severity)} | {_span(*occurrence)} | {_span(*detection)} | {NAMES[ours]} | {NAMES[theirs]} |")
    return lines


def priority_page(project: Project) -> str:
    lines = [
        "# DFMEA priority table", "",
        "Made from `modules/m6_dfmea/priority_table.py` and the project's `failure_modes.yaml` by "
        "`python -m scripts.export_priority_table`. Change those files, not this page.", "",
        "## How to read it", "",
        "Each failure mode gets three ratings from 1 to 10. The table turns them into one letter that says which risk "
        "to work on first. The ratings are not multiplied.", "",
        "- **Severity (S):** how bad the effect is. 10 is worst.",
        "- **Occurrence (O):** how likely the cause is. 10 is most likely.",
        "- **Detection (D):** how likely our checks are to miss it. 10 is most likely to be missed.",
        "- **High:** act, or record why the present controls are enough. **Medium:** should act. **Low:** could act.", "",
        "## The table", "",
        "| Severity | Occurrence | " + " | ".join(f"D {_span(*span)}" for span in DETECTION) + " |",
        "|---|---|" + "---|" * len(DETECTION)]
    for severity, rows in TABLE.items():
        lines += [f"| {_span(*severity)} | {_span(*occurrence)} | " + " | ".join(NAMES[letter] for letter in letters) + " |"
                  for occurrence, letters in rows.items()]
    lines += [
        "", "## Where it was read", "",
        "1. [Relyence white paper, 2020](https://relyence.com/wp-content/uploads/2020/09/FMEA-Risk-Assessment-White-Paper.pdf), "
        "pages 13 to 15. The table above is this copy.",
        "2. [Action Priority in new FMEA, IJSER 12(4), 2021](https://eprints.uklo.edu.mk/id/eprint/6566/), journal pages 923 and 924.",
        "3. [fmearatings.com](https://fmearatings.com/aiag-vda-fmea-tables), a web page read on 23 December 2026. It disagrees with "
        "the other two and is not used.", "",
        "Copies 1 and 2 agree wherever severity is 4 or more. For severity 2 to 3 with occurrence 8 to 10, copy 1 gives "
        "Medium for detection 5 to 10 and copy 2 seems to give Low. Copy 2 was read as text taken from its PDF, "
        "which is jumbled there.", "",
        "### Where copy 3 disagrees", "",
        "| Severity | Occurrence | Detection | This table | Copy 3 |", "|---|---|---|---|---|", *_disagreements(),
        "", "None of them is the AIAG and VDA handbook itself. Check the table against a licensed copy before relying on it.", "",
        f"## Starting ratings: {project.spec.name}", "",
        "The ratings are engineering judgement to start a review. No failure rate or detection capability was measured. "
        "Only the engineer sets the final ratings and priority.", "",
        "| ID | Failure mode | S | O | D | Priority | With copy 3 | Why this occurrence | Why this detection |",
        "|---|---|---|---|---|---|---|---|---|"]
    for mode in project.failure_modes.modes:
        text, start = mode.failure_mode.replace("|", "/"), mode.starting_ratings
        if mode.severity is None or start is None:
            lines.append(f"| {mode.item_id} | {text} | - | - | - | Not rated | - | - | - |")
            continue
        letter = published_priority(mode.severity, start.occurrence, start.detection)
        lines.append(f"| {mode.item_id} | {text} | {mode.severity} | {start.occurrence} | {start.detection} | "
                     f"{NAMES[letter]} | {NAMES[third_copy(mode.severity, start.occurrence, start.detection)]} | {start.occurrence_reason} | {start.detection_reason} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    PAGE.write_text(priority_page(load_project()), encoding="utf-8", newline="\n")
    print(f"Wrote {PAGE}")
