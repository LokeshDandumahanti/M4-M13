"""Search the research library, add a source to it, and rebuild its page.

    python -m scripts.library find "weld nut edge" --part "Seat"
    python -m scripts.library find "washer" --text          # also inside the saved papers
    python -m scripts.library add --title "..." --link https://... --topic "Bolts and joints" --says "..."
    python -m scripts.library page                          # rewrite START_HERE.html and the tables

knowledge/library/ in this repository is the catalogue. The papers, their text and the recall list are in a folder on
the Desktop, or where VAIPER_LIBRARY points. A source here is a lead or a reference. It is never an approved limit.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from datetime import date
from pathlib import Path

CATALOGUE = Path(__file__).resolve().parents[1] / "knowledge" / "library"
PAGE = Path(__file__).with_name("library_page.html")
FOLDER_NAME = "VAIPER Research Library"
READ, NOT_READ = "Opened and read", "Found in a search, not opened"


def library_folder() -> Path | None:
    """The folder with the papers, if this computer has it."""
    if named := os.environ.get("VAIPER_LIBRARY"):
        return Path(named)
    places = (Path.home() / "OneDrive" / "Desktop" / FOLDER_NAME, Path.home() / "Desktop" / FOLDER_NAME)
    return next((place for place in places if place.is_dir()), None)


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.is_file() else []


def save(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8", newline="\n")


def save_table(path: Path, rows: list[dict]) -> None:
    """A CSV that Excel opens with the right characters. Text that Excel would run as a formula is quoted."""
    def cell(value):
        text = "; ".join(map(str, value)) if isinstance(value, list) else value
        return "'" + text if isinstance(text, str) and text[:1] in ("=", "+", "-", "@") else text
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({name: cell(value) for name, value in row.items()} for row in rows)


def find(rows: list[dict], words: str, part: str = "", topic: str = "") -> list[dict]:
    """Rows that hold every word, in any field."""
    wanted = words.lower().split()
    return [row for row in rows if all(word in json.dumps(row, ensure_ascii=False).lower() for word in wanted)
            and part.lower() in " ".join(row.get("parts", [])).lower() and topic.lower() in row.get("topic", "").lower()]


def find_in_text(rows: list[dict], words: str, folder: Path) -> list[tuple[dict, list[int]]]:
    """Saved papers with every word on one page, and those page numbers."""
    wanted, found = words.lower().split(), []
    for row in rows:
        if row.get("text") and (path := folder / row["text"]).is_file():
            pages = path.read_text(encoding="utf-8", errors="replace").lower().split("\f")
            if hits := [number for number, page in enumerate(pages, 1) if all(word in page for word in wanted)]:
                found.append((row, hits))
    return sorted(found, key=lambda item: -len(item[1]))


def new_source(rows: list[dict], *, title: str, link: str, topic: str, says: str = "", parts: tuple[str, ...] = (),
               modules: str = "", kind: str = "Company page or guide", licence: str = "Not stated") -> dict:
    if not link.startswith(("https://", "http://")):
        raise ValueError("The link must start with https:// or http://.")
    if any(row["link"].rstrip("/") == link.rstrip("/") for row in rows):
        raise ValueError(f"The library already has {link}.")
    if topic not in (topics := sorted({row["topic"] for row in rows})):
        raise ValueError(f"Use one of these topics: {', '.join(topics)}.")
    return {"id": "S" + hashlib.sha256(link.encode()).hexdigest()[:8], "title": title, "link": link, "type": kind, "topic": topic,
            "parts": list(parts), "modules": modules, "read": READ if says else NOT_READ, "says": says, "used_for": [],
            "file": "", "text": "", "pages": None, "fmea_table_pages": [], "licence": licence, "training_use": "ask first",
            "notes": [], "found_by": [], "date": date.today().isoformat()}


def write_page(folder: Path) -> Path:
    """Write the page and the tables from the catalogue. The page works without the internet."""
    tables = {"sources": load(CATALOGUE / "sources.jsonl"), "fmea_rows": load(CATALOGUE / "fmea_rows.jsonl"),
              "recalls": load(folder / "data" / "recalls.jsonl")}
    (folder / "data").mkdir(parents=True, exist_ok=True)
    for name, rows in tables.items():
        if rows:
            save(folder / "data" / f"{name}.jsonl", rows)
            save_table(folder / "data" / f"{name}.csv", rows)
    data = json.dumps(tables, ensure_ascii=False).replace("<", "\\u003c")
    page = folder / "START_HERE.html"
    page.write_text(PAGE.read_text(encoding="utf-8").replace("/*DATA*/null", data), encoding="utf-8", newline="\n")
    return page


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    search = commands.add_parser("find", help="Search the catalogue")
    search.add_argument("words")
    search.add_argument("--part", default="", help="Only sources about this vehicle part")
    search.add_argument("--topic", default="")
    search.add_argument("--text", action="store_true", help="Also search inside the saved papers")
    add = commands.add_parser("add", help="Add one source")
    for name in ("title", "link", "topic"):
        add.add_argument(f"--{name}", required=True)
    add.add_argument("--says", default="", help="What it says, in your own words, once you have read it")
    add.add_argument("--part", action="append", default=[])
    add.add_argument("--modules", default="")
    commands.add_parser("page", help="Rewrite START_HERE.html and the tables")
    args = parser.parse_args()
    rows, folder = load(CATALOGUE / "sources.jsonl"), library_folder()

    if args.command == "find":
        found = find(rows, args.words, args.part, args.topic)
        for row in found[:40]:
            print(f"{row['id']}  {row['title'][:90]}\n    {row['type']} · {row['read']}\n    {row['link']}")
        print(f"{len(found)} sources")
        if args.text:
            if folder is None:
                parser.error(f"The folder '{FOLDER_NAME}' is not on this computer. Set VAIPER_LIBRARY to its place.")
            for row, pages in find_in_text(rows, args.words, folder)[:40]:
                print(f"{row['id']}  {row['title'][:90]}  pages {', '.join(map(str, pages[:12]))}\n    {folder / row['file']}")
        return 0
    if args.command == "add":
        try:
            rows.append(new_source(rows, title=args.title, link=args.link, topic=args.topic, says=args.says,
                                   parts=tuple(args.part), modules=args.modules))
        except ValueError as error:
            parser.error(str(error))
        save(CATALOGUE / "sources.jsonl", rows)
        print(f"Added {rows[-1]['id']}. The library has {len(rows)} sources.")
    if folder is None:
        if args.command == "page":
            parser.error(f"The folder '{FOLDER_NAME}' is not on this computer. Set VAIPER_LIBRARY to its place.")
        return 0
    print(f"Wrote {write_page(folder)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
