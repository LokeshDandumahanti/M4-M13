"""Read public US recall records about how a seat or belt anchorage is held, for an engineer to accept one by one.

    python -m scripts.fetch_recalls get --home runs/recalls            # download the public file and filter it
    python -m scripts.fetch_recalls list                               # what is waiting, and what is accepted
    python -m scripts.fetch_recalls accept 10V248000 --engineer "Name" --note "Why it applies"

A record is evidence that a failure has happened in a US vehicle. It gives no rate, so it never supports a rating.
The AI may cite a record only after a person accepts it. Nothing about any project is sent.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from modules.agents.sources import RECALLS, record_sha256

URL = "https://static.nhtsa.gov/odi/ffdd/rcl/FLAT_RCL_POST_2010.zip"
MAX_BYTES = 40_000_000
CAMPAIGN, MAKE, COMPONENT, KIND, RECEIVED, DEFECT, CONSEQUENCE = 1, 2, 6, 10, 15, 19, 20
COMPONENTS = re.compile(r"^SEATS(?!.*(HEATER|HEAD RESTRAINT|MOTORCYCLE|BARRIERS))|^SEAT BELTS.*(ANCHORAGE|CRITICAL FASTENERS)")
HELD_BY = re.compile(r"\b(brackets?|risers?|tracks?|rails?|pedestals?|anchor\w*|mount\w*|weld\w*|bolts?|nuts?|fasteners?)\b", re.I)
FAILED = re.compile(r"\b(crack\w*|fractur\w*|break\w*|broken|fail\w*|loose\w*|separat\w*|detach\w*|missing|torque\w*|corro\w*|incorrect\w*|not (?:be )?\w*ly)\b", re.I)


def records(lines) -> dict[str, dict]:
    """One record for each campaign that passes the filter, with the agency's text unchanged."""
    found: dict[str, dict] = {}
    for line in lines:
        row = line.rstrip("\r\n").split("\t")
        if len(row) < 24 or row[KIND] != "V" or not COMPONENTS.search(row[COMPONENT]):
            continue
        text = row[DEFECT]
        if not ("seat" in text.lower() and HELD_BY.search(text) and FAILED.search(text)):
            continue
        found.setdefault(row[CAMPAIGN], {
            "date": f"{row[RECEIVED][:4]}-{row[RECEIVED][4:6]}-{row[RECEIVED][6:]}", "make": row[MAKE],
            "component": row[COMPONENT], "text": text, "consequence": row[CONSEQUENCE], "accepted": None})
    return found


def merge(old: dict[str, dict], new: dict[str, dict]) -> dict[str, dict]:
    """Take the new text. An acceptance stays with its record, and lapses by its hash if the text changed."""
    return {key: {**item, "accepted": old.get(key, {}).get("accepted")} for key, item in sorted({**old, **new}.items())}


def read(path: Path = RECALLS) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(data: dict, path: Path = RECALLS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def download(home: Path) -> Path:
    home.mkdir(parents=True, exist_ok=True)
    target = home / "post2010.zip"
    if not target.is_file():
        with urllib.request.urlopen(URL, timeout=60) as response:
            content = response.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise ValueError(f"The file is larger than {MAX_BYTES / 1e6:.0f} MB. Nothing was saved.")
        target.write_bytes(content)
    return target


def accept(data: dict, campaign: str, engineer: str, note: str) -> dict:
    record = data["records"].get(campaign)
    if record is None:
        raise ValueError(f"There is no record {campaign}.")
    if not engineer.strip() or not note.strip():
        raise ValueError("Give your name and why the record applies.")
    record["accepted"] = {"engineer": engineer.strip(), "note": note.strip(), "at": datetime.now(timezone.utc).isoformat(),
                          "sha256": record_sha256(record)}
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = parser.add_subparsers(dest="what", required=True)
    get = what.add_parser("get")
    get.add_argument("--home", type=Path, default=Path("runs/recalls"), help="Folder for the downloaded file, outside Git")
    what.add_parser("list")
    one = what.add_parser("accept")
    one.add_argument("campaign")
    one.add_argument("--engineer", required=True)
    one.add_argument("--note", required=True)
    args = parser.parse_args()
    try:
        if args.what == "get":
            with zipfile.ZipFile(download(args.home)) as archive, archive.open(archive.namelist()[0]) as file:
                found = records(io.TextIOWrapper(file, encoding="cp1252", errors="replace"))
            old = read() if RECALLS.is_file() else {"projects": ["seat_riser"], "source": URL, "records": {}}
            write({**old, "records": merge(old["records"], found)})
            print(f"{len(found)} records in {RECALLS}. None may be cited until a person accepts it.")
        elif args.what == "accept":
            data = read()
            accept(data, args.campaign, args.engineer, args.note)
            write(data)
            print(f"{args.campaign} accepted by {args.engineer}.")
        else:
            for key, item in read()["records"].items():
                given = item["accepted"]
                state = "waiting" if not given else "accepted" if given["sha256"] == record_sha256(item) else "text changed, accept again"
                print(f"{key}  {item['date']}  {state}  {item['component']}\n    {item['text'][:200]}")
    except (ValueError, OSError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
