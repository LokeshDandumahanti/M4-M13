"""Write the versioned M8 deck manifest that M9 and later modules read."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from schemas.pipeline import DeckFile, DeckManifest, DeckManifestEntry
from schemas.versions import DECK_MANIFEST, check_schema

MANIFEST_NAME = "deck_manifest.json"


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def is_screening_case(case: dict) -> bool:
    """Single-foot CAE cases without a fully defined acceptance basis are screening evidence."""
    return case.get("acceptance_status") in {"PARTIAL", "INCOMPLETE"}


def write_deck_manifest(run_dir: Path, concept_id: str, cases: list[dict], preflight: dict | None = None) -> DeckManifest:
    """Record each planned deck with the hashes of the deck, mesh and node-set files."""
    m8_dir = run_dir / "m8_cae"
    plan_path = run_dir / "m7_dvp" / "dvp_package.json"
    status = {row["activity_id"]: row["status"] for row in (preflight or {}).get("decks", [])}
    shared = [f"{concept_id}_mesh.inp", f"{concept_id}_sets.inp"]
    entries = []
    for case in cases:
        deck = f"{concept_id}_{case['load_case_id']}.inp"
        if Path(deck).name != deck:
            raise ValueError("Invalid deck filename in the saved verification plan.")
        entries.append(DeckManifestEntry(
            dvp_id=case["dvp_id"],
            load_case_id=case["load_case_id"],
            analysis_type=case["analysis_type"],
            req_ids=list(case["req_ids"]),
            deck=f"m8_cae/{deck}",
            files=[DeckFile(file=f"m8_cae/{name}", sha256=_sha256(m8_dir / name)) for name in [deck, *shared]],
            preflight_status=status.get(case["dvp_id"], "NOT_CHECKED"),
            screening_only=is_screening_case(case),
        ))
    manifest = DeckManifest(
        run_id=run_dir.name,
        concept_id=concept_id,
        created_at=datetime.now(timezone.utc),
        plan_sha256=_sha256(plan_path),
        mesh_report_sha256=_sha256(m8_dir / "mesh_report.json"),
        decks=entries,
    )
    (m8_dir / MANIFEST_NAME).write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return manifest


def read_deck_manifest(run_dir: Path) -> DeckManifest | None:
    """Read and version-check a run's deck manifest. Older runs have none."""
    path = run_dir / "m8_cae" / MANIFEST_NAME
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    check_schema(data, DECK_MANIFEST, allow_legacy=False)
    return DeckManifest.model_validate(data)
