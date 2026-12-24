import copy
import shutil
import tempfile
import unittest
from pathlib import Path

import yaml
from build123d import Align, Box, BuildPart, Cylinder, Locations, Mode, Rotation, export_step

from core.content import FILES
from core.family import ConfigError
from core.project import PROJECTS, load_project
from modules.m8_cae_prep.couplings import check_clamp_areas
from modules.m8_cae_prep.deck_builder import build_calculix_deck
from modules.m8_cae_prep.mesher import mesh_step_for_calculix
from modules.m8_cae_prep.preflight import inspect_calculix_deck
from schemas.pipeline import DvpLoadCase, TaggedRegion

SEAT = yaml.safe_load((PROJECTS / "seat_riser" / "project.yaml").read_text(encoding="utf-8"))
T = 3.0


def region(tag, centre, low, high):
    grown = 0.2
    return TaggedRegion(tag=tag, entity_type="face", centroid_mm=centre,
                        bbox_min_mm=tuple(v - grown for v in low), bbox_max_mm=tuple(v + grown for v in high))


def node_sets(path: Path) -> dict[str, set[int]]:
    sets, current = {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("*NSET"):
            current = sets.setdefault(line.split("NSET=")[1], set())
        elif current is not None and not line.startswith("*"):
            current.update(int(item) for item in line.split(",") if item.strip())
    return sets


def coordinates(path: Path) -> dict[int, tuple[float, ...]]:
    points = {}
    for line in path.read_text(encoding="utf-8").splitlines()[2:]:
        if line.startswith("*"):
            break
        node, *xyz = line.split(",")
        points[int(node)] = tuple(map(float, xyz))
    return points


class TestInterfaceRoles(unittest.TestCase):
    """A 60 x 60 x 3 mm base with two bolts and an upright with one horizontal bolt hole."""

    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.folder = Path(cls.temporary.name)
        with BuildPart() as part:
            Box(60, 60, T, align=(Align.MIN, Align.CENTER, Align.MIN))
            with Locations((0, 0, 0)):
                Box(T, 60, 50, align=(Align.MIN, Align.CENTER, Align.MIN))
            with Locations((40, -18, T / 2), (40, 18, T / 2)):
                Cylinder(4.5, 10, mode=Mode.SUBTRACT)
            with Locations((T / 2, 0, 32)):
                Cylinder(4.5, 10, rotation=Rotation(0, 90, 0), mode=Mode.SUBTRACT)
        cls.step = cls.folder / "part.step"
        export_step(part.part, str(cls.step))
        cls.regions = [
            region("bolt_hole_1", (40, -18, T / 2), (35.5, -22.5, 0), (44.5, -13.5, T)),
            region("bolt_hole_2", (40, 18, T / 2), (35.5, 13.5, 0), (44.5, 22.5, T)),
            region("base_bottom", (30, 0, 0), (0, -30, 0), (60, 30, 0)),
            region("load_hole", (T / 2, 0, 32), (0, -4.5, 27.5), (T, 4.5, 36.5)),
            region("upright_face", (0, 0, 25), (0, -30, 0), (0, 30, 50)),
        ]

    def project(self, **changes):
        data = copy.deepcopy(SEAT)
        ring = {"joint": "bolt", "clamp_radius_mm": 8.0}
        data["interfaces"] = [
            {"id": "bolt_1", "role": "fixed", "region_tag": "bolt_hole_1", "clamp_face": "base_bottom", **ring},
            {"id": "bolt_2", "role": "fixed", "region_tag": "bolt_hole_2", "clamp_face": "base_bottom", **ring},
            {"id": "unit", "role": "loaded", "region_tag": "load_hole", "clamp_face": "upright_face", **ring},
        ]
        data["carried_mass"]["interface"] = "unit"
        data.update(changes)
        folder = Path(tempfile.mkdtemp(dir=self.folder))
        for name in FILES:
            shutil.copy(PROJECTS / "seat_riser" / name, folder)
        file = folder / "project.yaml"
        file.write_text(yaml.safe_dump(data), encoding="utf-8")
        return load_project(file)

    def mesh(self, project, name="part"):
        return mesh_step_for_calculix(concept_id=name, step_path=self.step, tagged_regions=self.regions,
                                      out_dir=self.folder, sheet_thickness_mm=T, project=project)

    def case(self, **changes):
        return DvpLoadCase(**{
            "dvp_id": "T-1", "load_case_id": "PULL", "name": "Pull", "verification_type": "CAE",
            "analysis_type": "linear_static", "req_ids": ["T-REQ-1"], "fixture_tags": ["bolt_hole_1", "bolt_hole_2"],
            "load_target_tag": "load_hole", "force_vector_N": (0.0, 0.0, -100.0), "acceptance_criterion": "none",
            **changes})

    def test_two_fixed_holes_and_one_loaded_hole_make_three_couplings(self):
        project = self.project()
        mesh, sets, report = self.mesh(project)
        found = node_sets(sets)
        self.assertEqual([name for name in found if name.endswith("_COUPLED")],
                         ["NSET_BOLT_1_COUPLED", "NSET_BOLT_2_COUPLED", "NSET_UNIT_COUPLED"])
        for analysis in ("linear_static", "modal"):
            deck = self.folder / f"part_{analysis}.inp"
            build_calculix_deck(self.case(analysis_type=analysis), "part", mesh, sets, self.regions, report, deck, project)
            text = deck.read_text(encoding="utf-8")
            self.assertEqual(text.count("*RIGID BODY"), 3)
            self.assertIn("900001, 1, 3, 0.0\n900004, 1, 3, 0.0\n900002, 1, 3, 0.0\n900005, 1, 3, 0.0\n", text)
            result = inspect_calculix_deck(deck, project=project)
            self.assertEqual((result["status"], result["issues"]), ("PASS", []))
        self.assertIn("990001, 900007", text)

        # The clamp ring of the horizontal hole is measured square to its own axis.
        points = coordinates(mesh)
        ring = found["NSET_UNIT_COUPLED"] - found["NSET_LOAD_HOLE"]
        self.assertTrue(ring)
        self.assertTrue(all(abs(points[n][0]) < 1e-6 and points[n][1] ** 2 + (points[n][2] - 32) ** 2 <= 64 + 1e-6
                            for n in ring))
        expected = {n for n in found["NSET_UPRIGHT_FACE"] if points[n][1] ** 2 + (points[n][2] - 32) ** 2 <= 64 - 1e-6}
        self.assertTrue(expected <= found["NSET_UNIT_COUPLED"])
        self.assertGreater(max(abs(points[n][2] - 32) for n in ring), 6.0)

    def test_mass_off_to_one_side_uses_its_full_offset(self):
        from modules.m8_cae_prep.deck_builder import _mass_lines
        from unittest.mock import patch

        project = self.project()
        with patch.object(type(project), "mass_position", return_value=(-20.0, 5.0, 40.0)):
            lines = _mass_lines(project, (0.0, 0.0, 30.0), 7, 8, 1, 2)
        self.assertEqual([line for line in lines if line.startswith("7, ") and ", 1.0, " in line], [
            "7, 1, 1.0, 1, 1, -1.0, 2, 2, -10.0000, 2, 3, 5.0000",
            "7, 2, 1.0, 1, 2, -1.0, 2, 1, 10.0000, 2, 3, 20.0000",
            "7, 3, 1.0, 1, 3, -1.0, 2, 1, -5.0000, 2, 2, -20.0000"])

    def test_missing_unknown_and_duplicate_interfaces_are_refused(self):
        items = self.project().spec.model_dump(mode="json", exclude_none=True)["interfaces"]
        with self.assertRaisesRegex(ConfigError, "no fixed interface"):
            self.project(interfaces=items[2:])
        with self.assertRaisesRegex(ConfigError, "two interfaces have the ID 'bolt_1'"):
            self.project(interfaces=[items[0], {**items[1], "id": "bolt_1"}, items[2]])
        with self.assertRaisesRegex(ConfigError, "no joint 'rivet'"):
            self.project(interfaces=[{**items[0], "joint": "rivet"}, *items[1:]])
        with self.assertRaisesRegex(ConfigError, "needs clamp_face and clamp_radius_mm"):
            self.project(interfaces=[{k: v for k, v in items[0].items() if k != "clamp_radius_mm"}, *items[1:]])
        project = self.project()
        report = self.mesh(project)[2]
        build = lambda case: build_calculix_deck(case, "part", self.folder / "part_mesh.inp", self.folder / "part_sets.inp",
                                                 self.regions, report, self.folder / "refused.inp", project)
        with self.assertRaisesRegex(ValueError, "not a loaded interface: base_bottom"):
            build(self.case(load_target_tag="base_bottom"))
        with self.assertRaisesRegex(ValueError, "not fixed or contact interfaces.*load_hole"):
            build(self.case(fixture_tags=["bolt_hole_1", "bolt_hole_2", "load_hole"]))
        with self.assertRaisesRegex(ValueError, "missing from fixture_tags.*bolt_hole_2"):
            build(self.case(fixture_tags=["bolt_hole_1"]))
        self.assertFalse((self.folder / "refused.inp").exists())

    def test_overlapping_and_empty_clamp_areas_are_refused(self):
        items = self.project().spec.model_dump(mode="json", exclude_none=True)["interfaces"]
        regions = {item.tag: item for item in self.regions}
        wide = self.project(interfaces=[{**items[0], "clamp_radius_mm": 20.0}, {**items[1], "clamp_radius_mm": 20.0}, items[2]])
        with self.assertRaisesRegex(ValueError, "'bolt_1' and 'bolt_2' overlap"):
            check_clamp_areas(wide.interfaces(), regions)
        # A ring inside the 4.5 mm hole selects nothing on the clamp face.
        small = self.project(interfaces=[{**items[0], "clamp_radius_mm": 3.0}, *items[1:]])
        with self.assertRaisesRegex(ValueError, "'bolt_1': no mesh nodes on 'base_bottom'"):
            self.mesh(small, "small")

    def test_mesh_reaching_the_reserved_nodes_is_refused(self):
        from unittest.mock import patch

        project = self.project()
        with patch.object(project.family, "recipe", project.family.recipe.model_copy(update={"first_reference_node": 500})):
            with self.assertRaisesRegex(ValueError, "IDs reserved for reference nodes"):
                self.mesh(project, "reserved")

    def test_contact_refuses_a_load_that_can_lift_the_face(self):
        items = self.project().spec.model_dump(mode="json", exclude_none=True)["interfaces"]
        pad = {"id": "base", "role": "contact", "region_tag": "base_bottom", "joint": "face", "bears_along": "-z",
               "cases": ["PULL"]}
        project = self.project(interfaces=[*items, pad])
        mesh, sets, report = self.mesh(project, "contact")
        tags = ["bolt_hole_1", "bolt_hole_2", "base_bottom"]
        build = lambda case: build_calculix_deck(case, "contact", mesh, sets, self.regions, report,
                                                 self.folder / "contact_PULL.inp", project).inp_path
        self.assertIn("NSET_BASE_SUPPORT, 3, 3, 0.0", Path(build(self.case(fixture_tags=tags))).read_text(encoding="utf-8"))
        for change in ({"force_vector_N": (0.0, 0.0, 100.0)}, {"force_vector_N": (5.0, 0.0, -100.0)},
                       {"moment_vector_Nm": (0.0, 1.0, 0.0)}):
            with self.assertRaisesRegex(ValueError, "can lift off"):
                build(self.case(fixture_tags=tags, **change))


if __name__ == "__main__":
    unittest.main()
