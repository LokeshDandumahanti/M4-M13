"""A part described as flat panels, bends and holes must equal the same part drawn in code."""
import json
import math
import tempfile
import unittest
from pathlib import Path

from core.family import ConfigError, load_family
from core.features import RuleUse, read_kinds, run_rule
from core.project import load_project
from core.sheet import Sheet, SheetPart, evaluate, flat_report
from modules.m4_concepts.dfm_check import run_rules
from modules.m4_concepts.templates import generate_concept
from schemas.pipeline import ConceptParameters
from tests.coded_plain_l import build_plain_l

FAMILY = load_family("formed_bolted_bracket")
SIZES = [{}, {"thickness_mm": 2.0, "inside_bend_radius_mm": 5.0}, {"height_mm": 95.0, "base_width_mm": 80.0, "bolt_spacing_mm": 40.0}]


def l_params(template: str, **changes) -> ConceptParameters:
    base = load_project("equipment_bracket").reference_concept().model_dump()
    return ConceptParameters(**{**base, "template_name": template, **changes})


GUSSETS = {"gusset_length_mm": 36.0, "gusset_height_mm": 40.0, "gusset_tip_mm": 12.0, "gusset_gap_mm": 8.0,
           "relief_width_mm": 5.0, "relief_depth_mm": 6.0}


def simple(front=None, holes=(), relief=None, extra=None, face="base") -> Sheet:
    """A 60 by 40 mm base of 2 mm sheet with one 20 mm flange on its far edge, bent at 3 mm radius."""
    return Sheet.model_validate({
        "thickness": 2, "inside_radius": 3, "holes": list(holes), "faces": {"face": {"panel": face, "side": "bottom"}},
        "panels": {"base": {"length": 60, "width": 40},
                   "front": {"joins": "base", "edge": "end", "bend": "up", "length": 20, **(front or {})}, **(extra or {})},
        **({"relief": {"width": relief[0], "depth": relief[1]}} if relief else {})})


class TestSheet(unittest.TestCase):
    def assertClose(self, a, b, where=""):
        if isinstance(a, dict):
            self.assertEqual(a.keys(), b.keys(), where)
            for key in a:
                self.assertClose(a[key], b[key], f"{where}/{key}")
        elif isinstance(a, (list, tuple)):
            self.assertEqual(len(a), len(b), where)
            for i, pair in enumerate(zip(a, b)):
                self.assertClose(*pair, f"{where}[{i}]")
        elif isinstance(a, float):
            self.assertAlmostEqual(a, b, places=6, msg=where)
        else:
            self.assertEqual(a, b, where)

    def test_the_described_l_is_the_same_solid_as_the_coded_one(self):
        for changes in SIZES:
            with self.subTest(changes=changes):
                coded, features, regions = build_plain_l(l_params("plain_L", **changes))
                described, new_features, new_regions = FAMILY.builder("plain_L")(l_params("plain_L", **changes))
                a, b = coded.part, described.part
                self.assertAlmostEqual(a.volume, b.volume, delta=1e-6 * a.volume)
                self.assertLess((a - b).volume + (b - a).volume, 1e-6 * a.volume)
                self.assertEqual((len(a.faces()), len(a.edges())), (len(b.faces()), len(b.edges())))
                # The coded builder places a bend at the sharp corner. The description uses the middle of its arc.
                strip = lambda rows: {row.tag: row.model_dump(exclude={"position_mm", "axis"} if row.kind == "bend" else set())
                                      for row in rows}
                self.assertClose(strip(features), strip(new_features))
                self.assertClose({row.tag: row.model_dump() for row in regions}, {row.tag: row.model_dump() for row in new_regions})

    def test_forming_checks_give_the_same_answer(self):
        project = load_project("equipment_bracket")
        for changes in ({}, {"bolt_from_upright_mm": 15.0}, {"inside_bend_radius_mm": 2.0}):
            params = l_params("plain_L", **changes)
            coded, described = (run_rules(params, build(params)[1], project)
                                for build in (build_plain_l, FAMILY.builder("plain_L")))
            with self.subTest(changes=changes):
                self.assertEqual([row.model_dump() for row in coded], [row.model_dump() for row in described])

    def test_flat_pattern_agrees_with_the_hand_calculation(self):
        sheet = FAMILY.sheets["plain_L"]
        flat = flat_report(sheet, l_params("plain_L"), 0.4)["flat"]
        # Flats 54 and 74 mm, and a quarter turn at radius 3 + 0.4 * 3 mm.
        self.assertAlmostEqual(flat["blank_mm"][0], 54.0 + 74.0 + math.pi / 2.0 * 4.2, places=3)
        self.assertEqual(flat["blank_mm"][1], 100.0)
        self.assertAlmostEqual(math.dist(*(hole["centre"] for hole in flat["holes"])), 60.0, places=3)

    def test_without_a_k_factor_the_blank_is_only_a_range(self):
        report = flat_report(FAMILY.sheets["plain_L"], l_params("plain_L"), None)
        self.assertEqual((report["status"], report["flat"]), ("NOT_EVALUATED", None))
        self.assertLess(report["blank_range_mm"]["low"][0], report["blank_range_mm"]["high"][0])
        with tempfile.TemporaryDirectory() as folder:
            generate_concept(l_params("plain_L"), Path(folder), project=load_project("equipment_bracket"))
            saved = json.loads(next(Path(folder).glob("*_flat.json")).read_text(encoding="utf-8"))
        self.assertEqual(saved, report)

    def test_a_z_bracket_needs_no_code(self):
        params = ConceptParameters(concept_id="Z", template_name="z_bracket", thickness_mm=2.5, inside_bend_radius_mm=3.0,
                                   height_mm=50.0, base_length_mm=60.0, base_width_mm=70.0, top_flange_length_mm=45.0,
                                   bolt_hole_dia_mm=9.0, bolt_spacing_mm=36.0)
        part, features, regions = FAMILY.builder("z_bracket")(params)
        t, r = 2.5, 3.0
        flats = (60 - t - r) + (50 - 2 * t - 2 * r) + (45 - t - r)
        area = t * flats + 2 * math.pi / 4 * ((r + t) ** 2 - r ** 2)
        self.assertAlmostEqual(part.part.volume, area * 70 - 4 * math.pi * 4.5 ** 2 * t, delta=1e-3)
        size = part.part.bounding_box().size
        self.assertClose((round(size.X, 6), round(size.Y, 6), round(size.Z, 6)), (60 + 45 - t, 70.0, 50.0))
        self.assertEqual([row.kind for row in features].count("bend"), 2)
        for tag in ("base_bottom", "top_face"):
            box = next(row for row in regions if row.tag == tag)
            inside = [face for face in part.part.faces() if all(
                low <= getattr(corner, axis) <= high for corner in (face.bounding_box().min, face.bounding_box().max)
                for axis, low, high in zip("XYZ", box.bbox_min_mm, box.bbox_max_mm))]
            self.assertEqual(len(inside), 1, tag)
        rows = {row.tag: row.measures for row in features if row.kind == "bolt_hole"}
        self.assertAlmostEqual(rows["base_hole_left"]["spacing_mm"], 36.0)

    def test_side_flanges_unfold_and_a_collision_is_refused(self):
        params = l_params("plain_L")
        def tray(front_width, side_length):
            return Sheet.model_validate({"thickness": 2, "inside_radius": 3, "panels": {
                "base": {"length": 60, "width": 40},
                "front": {"joins": "base", "edge": "end", "bend": "up", "length": 20, "width": front_width},
                "left": {"joins": "base", "edge": "left", "bend": "up", "length": side_length, "width": 60},
                "lip": {"joins": "left", "edge": "end", "bend": "down", "length": 10}}})
        good = SheetPart(tray(40, 20), params)
        corner = math.pi / 4 * (5 ** 2 - 3 ** 2)
        self.assertAlmostEqual(good.solid().part.volume,
                               2 * (60 * 40 + 20 * 40 + 20 * 60 + 10 * 60) + corner * (40 + 60 + 60), delta=1e-3)
        strip = math.pi / 2 * (3 + 0.4 * 2)
        self.assertClose(good.flat(0.4)["blank_mm"], [round(60 + strip + 20, 3), round(40 + 2 * strip + 20 + 10, 3)])
        bad = Sheet.model_validate({"thickness": 2, "inside_radius": 3, "panels": {
            "base": {"length": 30, "width": 40},
            "front": {"joins": "base", "edge": "end", "bend": "up", "length": 20},
            "back": {"joins": "base", "edge": "start", "bend": "up", "length": 30},
            "roof": {"joins": "front", "edge": "end", "bend": "up", "length": 40}}})
        with self.assertRaisesRegex(ValueError, "run into each other"):
            SheetPart(bad, params).solid()

    def test_an_angled_bend_agrees_with_the_hand_calculation(self):
        for bend, angle in (("up", 30.0), ("up", 60.0), ("down", 45.0), ("up", 120.0)):
            with self.subTest(bend=bend, angle=angle):
                part = SheetPart(simple(front={"bend": bend, "angle": angle}), l_params("plain_L"))
                a = math.radians(angle)
                self.assertAlmostEqual(part.solid().part.volume, 40 * (2 * (60 + 20) + a / 2 * (5 ** 2 - 3 ** 2)), delta=1e-3)
                size = part.solid().part.bounding_box().size
                # Height: the outside of the bend, then the flat, then the sheet edge if it points up.
                height = 5 - 5 * math.cos(a) + 20 * math.sin(a) + max(0.0, 2 * math.cos(a)) if bend == "up" else None
                if height:
                    self.assertAlmostEqual(size.Z, height, places=4)
                flat = part.flat(0.4)
                self.assertAlmostEqual(flat["blank_mm"][0], 80 + a * 3.8, places=3)
                self.assertEqual(flat["bends"][0]["angle_deg"], angle)

    def test_the_tool_clearance_is_not_stated_under_a_leaning_panel(self):
        for angle, stated in ((90.0, True), (120.0, False)):
            part = SheetPart(simple(front={"angle": angle}, holes=[
                {"tag": "a", "panel": "base", "at": [30, 0], "diameter": 8}]), l_params("plain_L"))
            self.assertEqual("tool_mm" in part.features()[0].measures, stated)

    def test_a_slot_is_measured_from_its_rim_and_unfolds(self):
        slot = {"tag": "s", "kind": "slot", "panel": "base", "at": [30, 5], "diameter": 8, "length": 14}
        for runs, edge, bend in (("along", 20 - 5 - 4, 60 - 30 - 7), ("across", 20 - 5 - 7, 60 - 30 - 4)):
            with self.subTest(runs=runs):
                part = SheetPart(simple(holes=[{**slot, "runs": runs}]), l_params("plain_L"))
                plain = SheetPart(simple(), l_params("plain_L")).solid().part.volume
                self.assertAlmostEqual(plain - part.solid().part.volume, 2 * (math.pi * 16 + 6 * 8), delta=1e-3)
                row = part.features()[0]
                self.assertEqual((row.kind, row.size_mm, row.measures["edge_mm"], row.measures["bend_mm"]), ("slot", 8, edge, bend))
                self.assertAlmostEqual(math.dist(*part.flat(0.4)["holes"][0]["slot_ends"]), 6.0)
        for wrong in ({**slot, "length": None}, {**slot, "kind": "locating_hole"}):
            with self.assertRaisesRegex(ValueError, "slot"):
                simple(holes=[wrong])
        # A slotted bolt hole counts as a bolt, at the worst place along its slot: 3 mm from the middle.
        bolt = {**slot, "kind": "bolt_hole", "runs": "across"}
        row = SheetPart(simple(holes=[bolt, {"tag": "r", "panel": "base", "at": [30, -15], "diameter": 8}]),
                        l_params("plain_L")).features()[0]
        self.assertEqual((row.measures["spacing_mm"], row.measures["centre_to_edge_mm"], row.measures["tool_mm"]), (17, 12, 33))
        with self.assertRaisesRegex(ValueError, "longer than it is wide"):
            SheetPart(simple(holes=[{**slot, "length": 8}]), l_params("plain_L"))

    def test_relief_is_cut_beside_a_narrow_flange_and_checked(self):
        def reliefs(part):
            return {row.tag: (row.size_mm, row.measures["depth_mm"]) for row in part.features() if row.kind == "relief"}

        project, params = load_project("equipment_bracket"), l_params("plain_L", thickness_mm=2.0)
        narrow = {"width": 24}
        none, cut = SheetPart(simple(front=narrow), params), SheetPart(simple(front=narrow, relief=(3, 6)), params)
        self.assertEqual(reliefs(none), {"front_bend_relief_1": (0, 0), "front_bend_relief_2": (0, 0)})
        self.assertEqual(reliefs(cut), {"front_bend_relief_1": (3, 6), "front_bend_relief_2": (3, 6)})
        self.assertAlmostEqual(none.solid().part.volume - cut.solid().part.volume, 2 * 2 * 3 * 6, delta=1e-3)
        self.assertEqual(len(cut.flat(0.4)["reliefs"]), 2)
        self.assertEqual(reliefs(SheetPart(simple(), params)), {})
        # Limits for 2 mm sheet with a 3 mm radius: width 1.5t = 3 mm, depth t + R = 5 mm.
        for part, status in ((none, "FAIL"), (cut, "PASS")):
            rules = {row.rule: row for row in run_rules(params, part.features(), project)}
            self.assertEqual((rules["relief_width"].status, rules["relief_depth"].status), (status, status))
            self.assertEqual((rules["relief_width"].limit_mm, rules["relief_depth"].limit_mm), (3.0, 5.0))
        # A hole near the notch is measured to the notch: its corner is at along 54, across 15.
        near = SheetPart(simple(front=narrow, relief=(3, 6), holes=[
            {"tag": "a", "panel": "base", "at": [50, 9], "diameter": 4}]), params)
        self.assertAlmostEqual(near.features()[0].measures["edge_mm"], 3.0)

    def test_bends_that_meet_at_a_corner_need_relief(self):
        side = {"joins": "base", "edge": "left", "bend": "up", "length": 20}
        full = SheetPart(simple(extra={"left": side}), l_params("plain_L"))
        self.assertEqual({row.tag for row in full.features() if row.kind == "relief" and row.size_mm == 0},
                         {"front_bend_relief_2", "left_bend_relief_1"})
        with self.assertRaisesRegex(ValueError, "cuts into another bend"):
            SheetPart(simple(front={"width": 34, "offset": -3}, extra={"left": side}, relief=(6, 6)), l_params("plain_L"))
        both = SheetPart(simple(front={"width": 34, "offset": -3}, relief=(6, 6), extra={
            "left": {**side, "width": 53, "offset": 3.5}}), l_params("plain_L"))
        self.assertTrue(all(row.size_mm == 6 for row in both.features() if row.kind == "relief"))
        both.solid()

    def test_cut_corners_take_away_their_area_and_unfold(self):
        params = l_params("plain_L")
        plain = SheetPart(simple(), params).solid().part.volume
        cases = {"trapezium": ({"end_left": [20, 10], "end_right": [15, 5]}, 100 + 37.5),
                 "point": ({"end_left": [20, 40]}, 400.0), "tip": ({"end_left": [20, 25], "end_right": [20, 15]}, 400.0)}
        for name, (cut, area) in cases.items():
            for angle in (90, 50):
                with self.subTest(name, angle=angle):
                    part = SheetPart(simple(front={"cut": cut, "angle": angle}), params)
                    full = SheetPart(simple(front={"angle": angle}), params).solid().part.volume
                    self.assertAlmostEqual(full - part.solid().part.volume, 2 * area, delta=1e-3)
        flat = SheetPart(simple(front={"cut": cases["point"][0]}), params).flat(0.4)["panels"]["front"]
        self.assertEqual(len(flat), 3)
        base = Sheet.model_validate({"thickness": 2, "inside_radius": 3, "panels": {"base": {
            "length": 60, "width": 40, "cut": {"start_left": [10, 8], "end_right": [6, 6]}}}})
        self.assertAlmostEqual(SheetPart(base, params).solid().part.volume, 2 * (2400 - 40 - 18), delta=1e-3)
        self.assertGreater(plain, 0)

    def test_distances_and_flange_length_follow_the_cut(self):
        params = l_params("plain_L")
        hole = {"tag": "a", "panel": "front", "at": [8, 0], "diameter": 4}
        part = SheetPart(simple(front={"cut": {"end_left": [15, 20]}}, holes=[hole]), params)
        rows = {row.tag: row for row in part.features()}
        # The cut runs from (5, 20) to (20, 0). The hole centre at (8, 0) is 12 * 20 / 25 = 9.6 mm from it.
        self.assertAlmostEqual(rows["a"].measures["centre_to_edge_mm"], 9.6)
        self.assertAlmostEqual(rows["a"].measures["edge_mm"], 7.6)
        self.assertAlmostEqual(rows["front_flange"].size_mm, 5.0)
        with self.assertRaisesRegex(ValueError, "outside panel"):
            SheetPart(simple(front={"cut": {"end_left": [15, 20]}}, holes=[{**hole, "at": [18, 10]}]), params)
        with self.assertRaisesRegex(ValueError, "longer than its end edge"):
            SheetPart(simple(front={"cut": {"end_left": [5, 25], "end_right": [5, 25]}}), params)
        with self.assertRaisesRegex(ValueError, "only its end corners"):
            simple(front={"cut": {"start_left": [5, 5]}})

    def test_a_flange_fits_the_edge_that_a_cut_leaves(self):
        lip = {"lip": {"joins": "front", "edge": "end", "bend": "down", "length": 10}}
        part = SheetPart(simple(front={"cut": {"end_left": [10, 12]}}, extra=lip), l_params("plain_L"))
        self.assertAlmostEqual(part.panels["lip"].width, 28.0)
        self.assertFalse([row for row in part.features() if row.kind == "relief"])
        part.solid(), part.flat(0.4)
        with self.assertRaisesRegex(ValueError, "wider than the edge"):
            SheetPart(simple(front={"cut": {"end_left": [10, 12]}}, extra={"lip": {**lip["lip"], "width": 30}}), l_params("plain_L"))

    def test_bent_gussets_mirror_each_other_and_stand_tall_at_the_upright(self):
        base = load_project("equipment_bracket").reference_concept().model_dump()
        params = ConceptParameters(**{**base, "template_name": "L_side_gussets", **GUSSETS})
        part = SheetPart(FAMILY.sheets["L_side_gussets"], params)
        solid = part.solid().part
        self.assertAlmostEqual(solid.center().Y, 0.0, places=4)
        for side in ("left", "right"):
            panel = part.panels[f"gusset_{side}"]
            tall = max((panel.point(*corner) for corner in panel.outline()), key=lambda point: (round(point[2], 6), -point[0]))
            self.assertAlmostEqual(tall[0], 6.0 + GUSSETS["gusset_gap_mm"])
        t, r = 3.0, 3.0
        flat = GUSSETS["gusset_height_mm"] - t - r
        length, tip = GUSSETS["gusset_length_mm"], GUSSETS["gusset_tip_mm"]
        added = 2 * (t * (flat * length - (flat - tip) * (length - tip) / 2) + math.pi / 4 * (36 - 9) * length)
        plain = SheetPart(FAMILY.sheets["plain_L"], l_params("plain_L")).solid().part.volume
        notches = 4 * t * GUSSETS["relief_width_mm"] * GUSSETS["relief_depth_mm"]
        self.assertAlmostEqual(solid.volume, plain + added - notches, delta=1e-2)
        part.flat(0.4)

    def test_a_panel_can_reach_past_its_bend(self):
        params = l_params("plain_L")
        front = {"width": 20, "offset": 4, "beyond": {"left": 9, "right": 3}}
        part = SheetPart(simple(front=front, relief=(3, 6)), params)
        self.assertAlmostEqual(part.solid().part.volume,
                               2 * (60 * 40 + 20 * 32 - 4 * 3 * 6) + math.pi / 4 * 16 * 20, delta=1e-3)
        size = part.solid().part.bounding_box()
        self.assertAlmostEqual(size.max.Y, 23.0)
        self.assertEqual(sum(row.kind == "relief" for row in part.features()), 4)
        flat = part.flat(0.4)
        ys = [y for _, y in flat["panels"]["front"]]
        base = [y for _, y in flat["panels"]["base"]]
        self.assertAlmostEqual(max(ys) - max(base), 3.0, places=3)
        self.assertAlmostEqual(max(y for _, y in flat["bends"][0]["strip"]) - max(base), -6.0, places=3)

    def pressed(self, *shapes, holes=(), **changes):
        data = simple(holes=holes).model_dump()
        data["pressed"] = [{"tag": f"rib_{i}", "panel": "base", "at": [25, 0], "side": "top", "depth": 5, "width": 18, **shape}
                           for i, shape in enumerate(shapes)]
        return SheetPart(Sheet.model_validate({**data, **changes}), l_params("plain_L"))

    def test_pressed_shapes_keep_the_sheet_thickness(self):
        flat = SheetPart(simple(), l_params("plain_L")).solid().part.volume
        slope, middle = math.pi / 4, 4.0          # 3 mm inside radius and half of the 2 mm sheet
        wall = (5 - 2 * middle * (1 - math.cos(slope))) / math.sin(slope)
        side, run = 2 * middle * slope + wall, 2 * middle * math.sin(slope) + wall * math.cos(slope)
        ends = math.pi * (2 * side * (9 - run / 2) + (9 - run) ** 2)
        for shape, straight in (({}, 0.0), ({"length": 30}, 12.0), ({"length": 30, "runs": "across"}, 12.0)):
            with self.subTest(shape=shape):
                part = self.pressed(shape)
                solid = part.solid().part
                area = 2 * straight * (side + 9 - run) + ends
                outline = 18 * straight + math.pi * 81
                self.assertAlmostEqual(solid.volume - flat, 2 * (area - outline), delta=1e-3)
                self.assertTrue(solid.is_valid)
                self.assertAlmostEqual(part.features()[-1].measures["stretch_pct"], 100 * (area / outline - 1), places=2)
        # A side of the sheet, a slope that a shallow shape cannot reach, and the marks on the blank.
        down = self.pressed({"side": "bottom"}, faces={}).solid().part.bounding_box()
        self.assertAlmostEqual(down.min.Z, -5.0, places=5)
        self.assertLess(self.pressed({"depth": 1.0}).pressed[0].angle, 45.0)
        blank, marked = SheetPart(simple(), l_params("plain_L")).flat(0.4), self.pressed({"length": 30}).flat(0.4)
        self.assertEqual(blank["blank_mm"], marked["blank_mm"])
        self.assertEqual(marked["pressed"][0]["ends"], [(19.0, 20.0), (31.0, 20.0)])

    def test_pressed_shapes_measure_and_check_what_is_around_them(self):
        hole = {"tag": "hole", "panel": "base", "at": [50, 0], "diameter": 6}
        part = self.pressed({"length": 30}, holes=[hole])
        rib = part.features()[-1]
        self.assertEqual({key: rib.measures[key] for key in ("edge_mm", "bend_mm", "hole_mm")},
                         {"edge_mm": 10.0, "bend_mm": 20.0, "hole_mm": 7.0})
        self.assertNotIn("pressed_mm", rib.measures)
        rules = FAMILY.rules
        def check(name, features, thickness=2.0):
            return run_rule(name, rules[name], RuleUse(requirement="X"), None, features, thickness, 3.0)
        self.assertEqual([check(name, [rib]).status for name in
                          ("pressed_depth", "pressed_to_edge", "pressed_to_bend", "pressed_to_hole", "pressed_spacing")],
                         ["PASS", "PASS", "PASS", "PASS", "NOT_APPLICABLE"])
        self.assertEqual(check("pressed_depth", [rib], 1.5).status, "FAIL")
        self.assertEqual(check("pressed_to_hole", [rib], 2.5).status, "FAIL")
        # The deepest of two shapes decides.
        deep = rib.model_copy(update={"tag": "deep", "measures": {**rib.measures, "depth_mm": 7.0}})
        self.assertEqual((check("pressed_depth", [rib, deep]).feature, check("pressed_depth", [deep, rib]).status), ("deep", "FAIL"))
        pair = self.pressed({"width": 16, "depth": 4, "at": [12, 0]}, {"width": 16, "depth": 4, "at": [40, 0]}).features()[-1]
        self.assertAlmostEqual(pair.measures["pressed_mm"], 12.0)

    def test_pressed_shapes_that_cannot_be_made_are_refused(self):
        hole = {"tag": "hole", "panel": "base", "at": [30, 0], "diameter": 6}
        for shapes, more, message in (
                ([{"width": 12}], {}, "too narrow"), ([{"depth": 0}], {}, "depth above 0"),
                ([{"length": 18}], {}, "longer than it is wide"), ([{"at": [5, 0]}], {}, "the edge of its panel"),
                ([{"at": [55, 0]}], {}, "a bend"), ([{}], {"holes": [hole]}, "a hole"),
                ([{}, {"at": [35, 0]}], {}, "another pressed shape"), ([{"side": "bottom"}], {}, "has to stay flat")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.pressed(*shapes, **more)

    def bend_rib(self, front=None, relief=None, holes=(), faces=None, **rib):
        data = simple(front=front, relief=relief, holes=holes).model_dump()
        data.update(faces=faces or {}, bend_ribs=[{"tag": "rib", "panel": "front", "reach": 10, "width": 14, **rib}])
        return SheetPart(Sheet.model_validate(data), l_params("plain_L"))

    def test_a_rib_across_a_bend_has_the_volume_of_its_sections(self):
        """Slice the part square to the bend. In each slice the tool and the sheet over it end at two straight lines."""
        part = SheetPart(FAMILY.sheets["L_bend_rib"], l_params("L_bend_rib", rib_reach_mm=12.0, rib_width_mm=24.0))
        plain = SheetPart(FAMILY.sheets["plain_L"], l_params("plain_L")).solid().part.volume
        rib, t, r = part.bend_ribs[0], 3.0, 3.0

        def corner(cut, radius):
            """Area of a rounded square corner on the bend's side of a 45 degree line, from the line's reach along each side."""
            to_line = (2 * radius - cut) / math.sqrt(2)          # from the centre of the rounding
            if to_line >= radius:
                return 0.0
            if cut >= radius:
                return cut ** 2 / 2 - (1 - math.pi / 4) * radius ** 2
            return radius ** 2 * math.acos(to_line / radius) - to_line * math.sqrt(radius ** 2 - to_line ** 2)

        def below(y, radius):
            y = abs(y)
            if y <= radius * math.cos(rib.slope):
                return radius - math.sqrt(radius ** 2 - y ** 2)
            return radius + (y - radius / math.cos(rib.slope)) / math.tan(rib.slope)

        steps, wide = 20000, 40.0
        added = 0.0
        for i in range(steps):
            y = wide * (i + 0.5) / steps
            tool = 12.0 + t + r - math.sqrt(2) * below(y, r)                    # reach on the outer faces
            over = 12.0 + t + r + math.sqrt(2) * (t - below(y, r + t)) - 2 * t   # reach on the inner faces
            added += 2 * wide / steps * (corner(over, r) - corner(tool, r + t))
        solid = part.solid().part
        self.assertAlmostEqual(solid.volume - plain, added, delta=0.05)
        self.assertTrue(solid.is_valid)
        self.assertAlmostEqual(solid.center().Y, 0.0, places=5)

    def test_a_rib_across_a_bend_follows_the_bend(self):
        from build123d import Vertex

        for front, relief in (({}, None), ({"bend": "down"}, None), ({"angle": 45}, None), ({"angle": 120}, None),
                              ({"edge": "start"}, None), ({"edge": "left"}, None), ({"edge": "right", "bend": "down"}, None),
                              ({"width": 30, "offset": 4, "beyond": {"left": 1}}, (3, 6))):
            with self.subTest(front=front):
                part = self.bend_rib(front, relief, offset=3)
                solid, rib = part.solid().part, part.bend_ribs[0]
                inner = part.t if rib.bend.up else 0.0
                # The printed outline is where the rib really leaves the inner faces of both panels.
                creases = [edge for edge in solid.edges() if edge.length < 40]
                for name, outline in rib.prints.items():
                    for point in outline[2:-2:6]:
                        spot = Vertex(*part.panels[name].point(*point, inner))
                        self.assertLess(min(edge.distance_to(spot) for edge in creases), 0.02)
                part.flat(0.4)

    def test_a_rib_across_a_bend_measures_and_refuses(self):
        hole = {"tag": "hole", "panel": "base", "at": [30, 0], "diameter": 6}
        rib = self.bend_rib(holes=[hole]).features()[-1]
        self.assertEqual((rib.kind, rib.measures["reach_mm"]), ("bend_rib", 10.0))
        # On the inner face the ridge ends further out: t / sin 45 along the panel, less the thickness.
        tip = 10 + 2 * math.sqrt(2) - 2
        self.assertAlmostEqual(rib.measures["hole_mm"], 60 - 30 - 3 - tip, places=3)
        with tempfile.TemporaryDirectory() as folder:
            for reach, passed in ((12.0, True), (12.5, False)):
                params = l_params("L_bend_rib", rib_reach_mm=reach, rib_width_mm=24.0)
                artifact, result = generate_concept(params, Path(folder), project=load_project("equipment_bracket"))
                self.assertEqual(result.passed, passed, result)
                self.assertTrue(any("sharp corner" in item for item in result.warnings))
            self.assertIn("pressed", read_kinds(Path(folder) / f"{params.concept_id}_features.json"))
        near = {**hole, "at": [48, 0]}
        for options, message in (({"width": 5}, "too small"), ({"reach": 0}, "above 0"), ({"holes": [near]}, "a hole"),
                                 ({"reach": 25}, "the edge of its panel"), ({"offset": 15}, "the edge of its panel"),
                                 ({"panel": "base"}, "starts with a bend"),
                                 ({"faces": {"face": {"panel": "base", "side": "top"}}}, "has to stay flat")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self.bend_rib(**options)

    def test_a_separate_plate_needs_a_weld_and_carries_nothing_else(self):
        base = {"thickness": 3.0, "inside_radius": 3.0, "panels": {
            "strip": {"length": 60, "width": 40},
            "plate": {"stands_at": [0, 23, 21.5], "length": 60, "width": 40}},
            "welds": [{"tag": "seam", "panels": ["plate", "strip"], "contact_width": "t / 2"}]}
        part = SheetPart(Sheet.model_validate(base), l_params("plain_L"))
        # The plate starts half a sheet up, so it covers half of the strip's edge over its full 60 mm.
        self.assertAlmostEqual(part.weld_lengths["seam"], 60.0, places=6)
        self.assertAlmostEqual(part.solid().part.volume, 3.0 * (60 * 40 + 60 * 40), places=3)
        flat = part.flat(0.4)
        self.assertEqual((flat["blank_mm"], list(flat["panels"]), flat["plates"]["plate"]["blank_mm"]), ([60.0, 40.0], ["strip"], [60.0, 40.0]))
        self.assertEqual([row.tag for row in part.features() if row.kind == "flange"], ["strip_flange"])
        plate = base["panels"]["plate"]
        for change, message in (({"welds": []}, "needs a weld"),
                                ({"panels": {**base["panels"], "plate": {**plate, "joins": "strip"}}}, "separate plate"),
                                ({"panels": {**base["panels"], "tab": {"joins": "plate", "edge": "end", "bend": "up", "length": 20}}}, "separate flat plate"),
                                ({"holes": [{"tag": "hole", "panel": "plate", "at": [20, 0], "diameter": 8}]}, "not covered")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                Sheet.model_validate({**base, **change})

    def test_welded_gussets_join_the_upright_and_touching_without_a_weld_is_refused(self):
        params = l_params("L_welded_gussets", **{**GUSSETS, "relief_width_mm": 6.0})
        sheet = FAMILY.sheets["L_welded_gussets"]
        part = SheetPart(sheet, params)
        # The gusset is 34 mm high above its bend, and its relief notch takes the lowest 6 mm.
        self.assertEqual({key: round(value, 6) for key, value in part.weld_lengths.items()}, {"weld_left": 28.0, "weld_right": 28.0})
        welds = {row.tag: row for row in part.features() if row.kind == "weld"}
        self.assertClose(welds["weld_left"].position_mm, (3.0, 50.0 + 3.0 + 1.5, 26.0))
        self.assertAlmostEqual(part.solid().part.center().Y, 0.0, places=4)
        self.assertEqual(flat_report(sheet, params, None)["welds"][0]["length_mm"], 28.0)
        with self.assertRaisesRegex(ValueError, "touch without a weld"):
            SheetPart(sheet.model_copy(update={"welds": ()}), params)
        for height, status in ((40.0, "FAIL"), (42.0, "PASS")):
            sized = l_params("L_welded_gussets", **{**GUSSETS, "relief_width_mm": 6.0, "gusset_height_mm": height})
            rule = next(row for row in run_rules(sized, SheetPart(sheet, sized).features(), load_project("equipment_bracket"))
                        if row.rule == "weld_length")
            self.assertEqual((rule.status, rule.value_mm, rule.limit_mm), (status, height - 12.0, 30.0))
        apart = FAMILY.sheets["L_side_gussets"]
        with self.assertRaisesRegex(ValueError, "nothing to join"):
            SheetPart(apart.model_copy(update={"welds": sheet.welds}), l_params("L_side_gussets", **GUSSETS))
        with tempfile.TemporaryDirectory() as folder:
            _, dfm = generate_concept(params, Path(folder), project=load_project("equipment_bracket"))
        self.assertTrue(any("weld_left (28.0 mm)" in item and "strength" in item for item in dfm.warnings), dfm.warnings)

    def test_a_tilted_face_selects_only_itself(self):
        import gmsh
        from build123d import export_step
        from modules.m8_cae_prep.couplings import surfaces_in

        part = SheetPart(simple(front={"angle": 40, "width": 30}, relief=(3, 6), holes=[
            {"tag": "a", "panel": "front", "at": [10, 0], "diameter": 8}], face="front"), l_params("plain_L"))
        regions = {row.tag: row for row in part.regions()}
        with tempfile.TemporaryDirectory() as folder:
            export_step(part.solid().part, str(Path(folder) / "a.step"))
            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.model.occ.importShapes(str(Path(folder) / "a.step"))
                gmsh.model.occ.synchronize()
                box = regions["face"]
                self.assertGreater(len(gmsh.model.getEntitiesInBoundingBox(*box.bbox_min_mm, *box.bbox_max_mm, dim=2)), 1)
                face, hole = surfaces_in(box), surfaces_in(regions["a"])
                self.assertEqual([gmsh.model.getType(2, item).lower() for item in face], ["plane"])
                self.assertAlmostEqual(gmsh.model.occ.getMass(2, face[0]), 30 * 20 - math.pi * 16, places=3)
                self.assertEqual([gmsh.model.getType(2, item).lower() for item in hole], ["cylinder"])
            finally:
                gmsh.finalize()

    def test_only_formulas_of_declared_dimensions_are_accepted(self):
        self.assertEqual(evaluate("(a - 2) / 4 * -1", {"a": 10.0}), -2.0)
        for text in ("a ** 2", "__import__('os')", "b + 1", "a.real", "1 / 0", "a +"):
            with self.subTest(text=text), self.assertRaises(ConfigError):
                evaluate(text, {"a": 1.0})

    def test_a_wrong_description_is_refused(self):
        base = {"length": 10, "width": 10}
        side = {"joins": "base", "edge": "end", "bend": "up", "length": 10}
        for panels in ({"base": {"length": 10}}, {"base": base, "a": {**side, "joins": "x"}}, {"base": base, "a": side, "b": side},
                       {"base": base, "a": side, "b": {**side, "joins": "a", "edge": "start"}}):
            with self.subTest(panels=panels), self.assertRaises(ValueError):
                Sheet.model_validate({"thickness": 2, "inside_radius": 2, "panels": panels})


if __name__ == "__main__":
    unittest.main()
