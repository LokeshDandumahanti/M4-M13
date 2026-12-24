"""Write JSON Schema files for the versioned run artifacts to schemas/json/.

    uv run --no-sync python -m scripts.export_schemas

tests/test_schema_versions.py fails when the files are out of date.
"""

from __future__ import annotations

import json
from pathlib import Path

from modules.m7_dvp.dvp_generator import DvpPackage
from schemas.pipeline import DeckManifest, M9Report, VerificationEvidenceRecord
from schemas.versions import DECK_MANIFEST, DVP_PACKAGE, M9_CASE_REPORT, SCHEMA_VERSIONS, VERIFICATION_EVIDENCE

OUT = Path(__file__).resolve().parents[1] / "schemas" / "json"
MODELS = {
    DVP_PACKAGE: DvpPackage,
    DECK_MANIFEST: DeckManifest,
    VERIFICATION_EVIDENCE: VerificationEvidenceRecord,
    M9_CASE_REPORT: M9Report,
}


def rendered() -> dict[str, str]:
    files = {}
    for name, model in MODELS.items():
        schema = model.model_json_schema()
        schema["$id"] = f"{name}/{SCHEMA_VERSIONS[name]}"
        schema["title"] = f"{name} {SCHEMA_VERSIONS[name]}"
        files[f"{name}.schema.json"] = json.dumps(schema, indent=2, sort_keys=True) + "\n"
    return files


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in rendered().items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"Wrote {OUT / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
