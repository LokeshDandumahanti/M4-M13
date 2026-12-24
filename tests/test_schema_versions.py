import json
from pathlib import Path
from unittest import TestCase

from modules.m7_dvp.dvp_generator import generate_dvp_from_spec
from scripts.export_schemas import OUT, rendered
from schemas.versions import (
    DECK_MANIFEST, DVP_PACKAGE, LEGACY_VERSION, SCHEMA_VERSIONS, SchemaVersionError, check_schema, schema_tag,
)


class TestSchemaVersions(TestCase):
    def test_generated_plan_carries_its_schema_version(self):
        plan = json.loads(generate_dvp_from_spec().model_dump_json())
        self.assertEqual(plan["schema_name"], DVP_PACKAGE)
        self.assertEqual(check_schema(plan, DVP_PACKAGE), SCHEMA_VERSIONS[DVP_PACKAGE])

    def test_legacy_artifacts_read_as_version_zero_only_when_allowed(self):
        self.assertEqual(check_schema({"document_id": "SRB-REQ-001"}, DVP_PACKAGE), LEGACY_VERSION)
        with self.assertRaises(SchemaVersionError):
            check_schema({}, DECK_MANIFEST, allow_legacy=False)

    def test_minor_versions_are_readable_and_major_versions_are_not(self):
        self.assertEqual(check_schema({"schema_name": DVP_PACKAGE, "schema_version": "1.4.0"}, DVP_PACKAGE), "1.4.0")
        with self.assertRaises(SchemaVersionError):
            check_schema({"schema_name": DVP_PACKAGE, "schema_version": "2.0.0"}, DVP_PACKAGE)
        with self.assertRaises(SchemaVersionError):
            check_schema(schema_tag(DECK_MANIFEST), DVP_PACKAGE)

    def test_exported_json_schemas_are_current(self):
        for name, text in rendered().items():
            path = OUT / name
            self.assertTrue(path.is_file(), f"Run python -m scripts.export_schemas to create {name}.")
            self.assertEqual(path.read_text(encoding="utf-8"), text,
                             f"{name} is out of date. Run python -m scripts.export_schemas.")

    def test_model_defaults_match_the_version_registry(self):
        for name in SCHEMA_VERSIONS:
            schema = json.loads((OUT / f"{name}.schema.json").read_text(encoding="utf-8"))
            self.assertEqual(schema["properties"]["schema_version"]["default"], SCHEMA_VERSIONS[name])
            self.assertEqual(schema["properties"]["schema_name"]["default"], name)
