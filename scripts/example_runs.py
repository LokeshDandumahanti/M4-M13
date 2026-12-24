"""Saved example runs for the workbench, without the large CalculiX output files.

    uv run --no-sync python -m scripts.example_runs          # unpack them into runs/
    uv run --no-sync python -m scripts.example_runs --pack runs/<name>

A packed run keeps every file except the raw .dat and .frd solver output and the models of a mesh check. Folder paths of the computer that made
the run are shortened to paths inside this repository, and the manifest hash of each file changed that way is updated. The run keeps its name, because its solver records are tied to it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "seat_riser"
MAIN = "c7b-full"
LEFT_OUT = {".dat", ".frd"}


def _local_prefixes() -> list[bytes]:
    """This repository's folder and the main checkout's, as they appear in plain text and in JSON."""
    folders = [ROOT, *[parent for parent in ROOT.parents if (parent / ".git").is_dir()]]
    texts = []
    for folder in folders:
        windows = str(folder) + "\\"
        texts += [windows.replace("\\", "\\\\"), windows, folder.as_posix() + "/"]
    return [text.encode() for text in dict.fromkeys(texts)]


def pack(run: Path, target: Path) -> Path:
    files = {path.relative_to(run).as_posix(): path.read_bytes() for path in sorted(run.rglob("*"))
             if path.is_file() and path.suffix not in LEFT_OUT and path.parent.parent.name != "mesh_check"}
    changed = {}
    for name, data in files.items():
        if name.endswith(".json"):
            for prefix in _local_prefixes():
                data = data.replace(prefix, b"")
            if data != files[name]:
                changed[name] = data
    files.update(changed)
    manifest = json.loads(files["run_manifest.json"])
    for item in manifest["artifacts"]:
        if item["path"] in changed and item["path"] != "run_manifest.json":
            item["sha256"] = hashlib.sha256(changed[item["path"]]).hexdigest()
    files["run_manifest.json"] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()
    if left := [name for name, data in files.items() if str(Path.home()).encode() in data.replace(b"\\\\", b"\\")
                or Path.home().as_posix().encode() in data]:
        raise ValueError(f"These files still name a personal folder: {left}")
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_LZMA) as archive:
        for name, data in files.items():
            archive.writestr(zipfile.ZipInfo(name), data, zipfile.ZIP_LZMA)
    return target


def unpack(archive: Path, runs: Path) -> Path | None:
    """The new run folder, or None if a run of that name exists. An existing run is never changed."""
    target = runs / archive.stem
    if target.exists():
        return None
    runs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runs, prefix=".example-") as folder:
        made = Path(folder) / archive.stem
        with zipfile.ZipFile(archive) as source:
            source.extractall(made)
        shutil.move(made, target)
    os.utime(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description="Unpack the example runs, or pack one.")
    parser.add_argument("--pack", type=Path, metavar="RUN")
    args = parser.parse_args()
    if args.pack:
        made = pack(args.pack, EXAMPLES / f"{args.pack.name}.zip")
        print(f"Wrote {made.relative_to(ROOT)} ({made.stat().st_size / 1e6:.1f} MB)")
        return
    # The workbench opens the newest run, so the main concept goes last.
    for archive in sorted(EXAMPLES.glob("*.zip"), key=lambda path: (path.stem == MAIN, path.stem)):
        made = unpack(archive, ROOT / "runs")
        print(f"{archive.stem}: {'unpacked into runs/' if made else 'already in runs/, left as it is'}")


if __name__ == "__main__":
    main()
