"""The published AIAG and VDA Action Priority table for a design FMEA. The engineer chose it on 22 December 2026.

Read in the Relyence white paper of 2020. A 2021 journal paper prints the same values wherever severity is 4 or more.
For severity 2 to 3 with occurrence 8 to 10 the two copies seem to differ, so check those rows against a licensed
handbook. A third copy, on fmearatings.com, disagrees in more places: docs/general/DFMEA_PRIORITY_TABLE.md. The letter is a suggestion. The engineer enters the Action Priority.
"""

from __future__ import annotations

from core.project import Project

DETECTION = ((7, 10), (5, 6), (2, 4), (1, 1))
# Severity range, then occurrence range, then one letter for each detection range above.
TABLE = {
    (9, 10): {(8, 10): "HHHH", (6, 7): "HHHH", (4, 5): "HHHM", (2, 3): "HMLL", (1, 1): "LLLL"},
    (7, 8): {(8, 10): "HHHH", (6, 7): "HHHM", (4, 5): "HMMM", (2, 3): "MMLL", (1, 1): "LLLL"},
    (4, 6): {(8, 10): "HHMM", (6, 7): "MMML", (4, 5): "MLLL", (2, 3): "LLLL", (1, 1): "LLLL"},
    (2, 3): {(8, 10): "MMLL", (6, 7): "LLLL", (4, 5): "LLLL", (2, 3): "LLLL", (1, 1): "LLLL"},
    (1, 1): {(1, 10): "LLLL"},
}


def _row(table: dict, rating: int):
    return next(value for (low, high), value in table.items() if low <= rating <= high)


def published_priority(severity: int, occurrence: int, detection: int) -> str:
    """H, M or L from the published table."""
    if not all(1 <= rating <= 10 for rating in (severity, occurrence, detection)):
        raise ValueError("Ratings run from 1 to 10.")
    column = next(index for index, (low, high) in enumerate(DETECTION) if low <= detection <= high)
    return _row(_row(TABLE, severity), occurrence)[column]


def starting_priorities(project: Project) -> dict:
    """The priority the table gives for the starting ratings of each failure mode, and the modes without ratings."""
    rows, unrated = [], []
    for mode in project.failure_modes.modes:
        if mode.severity is None or mode.starting_ratings is None:
            unrated.append(mode.item_id)
            continue
        ratings = (mode.severity, mode.starting_ratings.occurrence, mode.starting_ratings.detection)
        rows.append({"item_id": mode.item_id, "ratings": list(ratings), "priority": published_priority(*ratings)})
    findings = [f"{name}: {', '.join(found)}." for letter, name in (("H", "High"), ("M", "Medium"), ("L", "Low"))
                if (found := [row["item_id"] for row in rows if row["priority"] == letter])]
    if unrated:
        findings.append(f"No starting ratings, so no priority: {', '.join(unrated)}. The engineer sets them.")
    if rows:
        findings.append("The table was read in published copies. Check it against a licensed handbook.")
    return {"rows": rows, "unrated": unrated, "findings": findings}
