"""Versioned identifiers for the JSON artifacts that downstream modules consume.

Each shared artifact carries ``schema_name`` and ``schema_version`` (semantic
versioning). Readers accept any version with the same major number. A major
bump means a field was removed, renamed or changed meaning. Add optional
fields with a minor bump. Artifacts written before versioning have no
``schema_version`` and are read as the legacy ``0.0.0`` version.
"""

from __future__ import annotations

DVP_PACKAGE = "vaiper.dvp_package"
DECK_MANIFEST = "vaiper.deck_manifest"
VERIFICATION_EVIDENCE = "vaiper.verification_evidence"
M9_CASE_REPORT = "vaiper.m9_case_report"

SCHEMA_VERSIONS: dict[str, str] = {
    DVP_PACKAGE: "1.1.0",
    DECK_MANIFEST: "1.0.0",
    VERIFICATION_EVIDENCE: "1.0.0",
    M9_CASE_REPORT: "1.0.0",
}

LEGACY_VERSION = "0.0.0"


class SchemaVersionError(ValueError):
    """An artifact has the wrong schema name or an unsupported major version."""


def schema_tag(name: str) -> dict[str, str]:
    """Return the two header fields to write at the top of an artifact."""
    return {"schema_name": name, "schema_version": SCHEMA_VERSIONS[name]}


def _major(version: str) -> int:
    try:
        return int(version.split(".", 1)[0])
    except (AttributeError, ValueError) as exc:
        raise SchemaVersionError(f"Invalid schema version: {version!r}") from exc


def check_schema(document: dict, name: str, *, allow_legacy: bool = True) -> str:
    """Check that ``document`` can be read as schema ``name`` and return its version."""
    if name not in SCHEMA_VERSIONS:
        raise SchemaVersionError(f"Unknown schema: {name}")
    found_name = document.get("schema_name")
    version = document.get("schema_version")
    if version is None and found_name is None:
        if not allow_legacy:
            raise SchemaVersionError(f"{name}: the artifact has no schema version.")
        return LEGACY_VERSION
    if found_name != name:
        raise SchemaVersionError(f"Expected schema {name}, found {found_name}.")
    if _major(version) != _major(SCHEMA_VERSIONS[name]):
        raise SchemaVersionError(
            f"{name} {version} is not readable by this version (supports {SCHEMA_VERSIONS[name]})."
        )
    return version
