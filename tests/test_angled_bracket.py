"""A base with an angled tab, a slot and bend relief goes through M4 to M8. It is described as data only."""
import json
import math
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml

from core.project import PROJECTS, load_project
from orchestrator import run_m4_to_m8_pipeline

CONCEPT = {"concept_id": "T1_angled_tab_ASSUMPTION", "template_name": "angled_tab", "thickness_mm": 3.0, "base_flat_mm": 44.0,
           "base_width_mm": 90.0, "tab_flat_mm": 30.0, "tab_width_mm": 60.0, "bend_angle_deg": 40.0,
           "inside_bend_radius_mm": 3.0, "relief_width_mm": 5.0, "relief_depth_mm": 7.0, "bolt_hole_dia_mm": 9.0,
           "bolt_spacing_mm": 44.0, "bolt_from_bend_mm": 25.0, "slot_length_mm": 14.0}


def angled_project(folder: Path):
    """The equipment bracket's project with this shape and its two joints and loaded face."""
    data = yaml.safe_load((PROJECTS / "equipment_bracket" / "project.yaml").read_text(encoding="utf-8"))
    for item, (tag, face) in zip(data["interfaces"], (("base_hole", "base_bottom"), ("base_slot", "base_bottom"),
                                                      ("tab_outer_face", None))):
        item["region_tag"] = tag
        if face:
            item["clamp_face"] = face
    data["concepts"], data["reference_concept"] = [CONCEPT], CONCEPT["concept_id"]
    shutil.copytree(PROJECTS / "equipment_bracket", folder / data["id"])
    (folder / data["id"] / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return load_project(folder / data["id"])


class TestAngledBracket(unittest.TestCase):
    def test_it_reaches_checked_decks(self):
        with tempfile.TemporaryDirectory() as folder:
            run = Path(folder) / "run"
            run_m4_to_m8_pipeline(run_dir=run, project=angled_project(Path(folder)))

            def read(name):
                return json.loads((run / name).read_text(encoding="utf-8"))

            name = CONCEPT["concept_id"]
            rules = {row["rule"]: row for row in read(f"m4_concepts/{name}_features.json")["rules"]}
            for rule, value, limit in (("relief_width", 5.0, 4.5), ("relief_depth", 7.0, 6.0), ("hole_to_bend", 20.5, 10.5), ("bolt_spacing", 41.5, 21.6)):
                self.assertEqual((rules[rule]["value_mm"], rules[rule]["limit_mm"], rules[rule]["status"]), (value, limit, "PASS"))
            self.assertIn("base_slot", rules["hole_to_edge"]["checked"])
            mesh = read("m8_cae/mesh_report.json")
            self.assertTrue(mesh["sop_compliant"])
            # Without the finer mesh, a bend this shallow gets 2 elements across it.
            self.assertGreaterEqual(mesh["local_refinement_evidence"]["fillet_min_elements_across_arc"], 3)
            preflight = read("m8_cae/preflight_report.json")
            self.assertEqual((preflight["passed"], preflight["failed"]), (3, 0))
            # The loaded face is tilted by 40 degrees. Every node in its set must lie in one plane.
            nodes = {int(row[0]): tuple(map(float, row[1:])) for row in re.findall(
                r"(?m)^(\d+), (-?[\d.]+), (-?[\d.]+), (-?[\d.]+)$", (run / "m8_cae" / f"{name}_mesh.inp").read_text())}
            text = (run / "m8_cae" / f"{name}_sets.inp").read_text()
            picked = [int(n) for n in re.findall(r"\d+", text.split("NSET=NSET_TAB_OUTER_FACE\n")[1].split("*")[0])]
            self.assertGreater(len(picked), 100)
            region = next(row for row in read(f"m4_concepts/{name}_metadata.json")["tagged_regions"] if row["tag"] == "tab_outer_face")
            self.assertAlmostEqual(abs(region["normal"][2]), math.cos(math.radians(40.0)), places=6)
            for node in picked:
                self.assertLess(abs(sum(n * (x - c) for n, x, c in zip(region["normal"], nodes[node], region["centroid_mm"]))), 1e-3)


if __name__ == "__main__":
    unittest.main()
