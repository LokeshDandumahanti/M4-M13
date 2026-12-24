"""Build a bent-sheet part from a description: flat panels joined by bends, with holes and slots cut through
and ribs or embosses pressed in, on a panel or across a bend.

The first panel lies flat with its length along X and its width along Y. Every other panel hangs on an edge
of an earlier one. "bottom" and "top" name the two sides of the sheet and follow it round every bend.
The same description gives the solid, the measured features, the tagged faces and the flat pattern.
"""

from __future__ import annotations

import ast
import math
import operator
from typing import Literal, NamedTuple

from pydantic import Field, model_validator

from core.family import ConfigError, Strict, parse
from core.features import Feature
from schemas.pipeline import ConceptParameters, TaggedRegion

Formula = str | float
OPERATIONS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
# The neutral line of a bend lies between these fractions of the thickness from the inside face. The upper
# bound is the middle of the sheet. The lower one is the air-forming minimum, (4 - pi) / pi.
K_RANGE = ((4.0 - math.pi) / math.pi, 0.5)


Corner = Literal["end_left", "end_right", "start_left", "start_right"]


class Panel(Strict):
    """A flat rectangle, with any corners cut off. ``length`` and ``width`` are its flat sizes, without any bend."""
    length: Formula
    width: Formula | None = None          # the parent's edge length when it is left out
    joins: str | None = None
    edge: Literal["start", "end", "left", "right"] | None = None
    bend: Literal["up", "down"] | None = None
    angle: Formula = 90.0                 # degrees the sheet turns through at the bend
    bend_tag: str | None = None
    offset: Formula = 0.0                 # sideways shift along the parent's edge
    beyond: dict[Literal["left", "right"], Formula] = {}      # how far the panel reaches past the ends of its bend
    cut: dict[Corner, tuple[Formula, Formula]] = {}      # straight cut across a corner: size along, size across
    stands_at: tuple[Formula, Formula, Formula] | None = None    # a separate flat plate, upright, with its length along X


class Hole(Strict):
    tag: str
    kind: Literal["bolt_hole", "locating_hole", "slot"] = "bolt_hole"
    panel: str
    at: tuple[Formula, Formula]           # from the middle of the panel's start edge: along, across
    diameter: Formula                     # the width of a slot
    length: Formula | None = None         # overall length of a slot, or of a slotted bolt hole
    runs: Literal["along", "across"] = "along"

    @model_validator(mode="after")
    def slots_have_a_length(self):
        if (self.kind == "slot" and self.length is None) or (self.kind == "locating_hole" and self.length is not None):
            raise ValueError(f"'{self.tag}': a slot needs a length, and a locating hole is round (use kind: slot)")
        return self


class Pressed(Strict):
    """A rib, or a round emboss when it has no length, pressed out of a flat panel. The sheet keeps its thickness."""
    tag: str
    panel: str
    at: tuple[Formula, Formula]           # its middle, from the middle of the panel's start edge: along, across
    side: Literal["bottom", "top"]        # the side it stands out from
    depth: Formula                        # how far the sheet is moved
    width: Formula                        # where the sheet leaves the flat, so it includes the sloping walls
    length: Formula | None = None         # overall length of a rib
    runs: Literal["along", "across"] = "along"
    wall_angle: Formula = 45.0            # steepest slope of the wall, in degrees from the panel


class BendRib(Strict):
    """A rib pressed into a bend from the outside. Its ridge runs straight from one panel to the other."""
    tag: str
    panel: str                            # the panel whose bend at the start edge gets the rib
    offset: Formula = 0.0                 # sideways from the middle of that bend
    reach: Formula                        # from each end of the bend to where the ridge leaves the outer face
    width: Formula                        # opening on the outside, in the middle of the bend


class Relief(Strict):
    """Notch cut beside every bend that stops short of the edge it is on. ``depth`` runs from the start of the bend."""
    width: Formula
    depth: Formula


class FaceTag(Strict):
    panel: str
    side: Literal["bottom", "top"]


class Weld(Strict):
    """Two panels that touch, joined over their whole contact. The solid treats them as one piece of sheet metal."""
    tag: str
    panels: tuple[str, str]
    contact_width: Formula = "t"          # less than t where the edges overlap only in part, as in a half-open corner joint


class Sheet(Strict):
    thickness: Formula
    inside_radius: Formula
    at: tuple[Formula, Formula, Formula] = (0.0, 0.0, 0.0)
    panels: dict[str, Panel] = Field(min_length=1)
    relief: Relief | None = None
    holes: tuple[Hole, ...] = ()
    pressed: tuple[Pressed, ...] = ()
    bend_ribs: tuple[BendRib, ...] = ()
    welds: tuple[Weld, ...] = ()
    faces: dict[str, FaceTag] = {}

    @model_validator(mode="after")
    def panels_form_a_tree(self):
        used, seen = set(), []
        for name, panel in self.panels.items():
            joined = (panel.joins, panel.edge, panel.bend)
            if seen and panel.stands_at is not None:
                if any(joined) or panel.beyond or panel.width is None:
                    raise ValueError(f"panel '{name}' is a separate plate, so it needs a width and no 'joins', 'edge', 'bend' or 'beyond'")
                if not any(name in weld.panels for weld in self.welds):
                    raise ValueError(f"panel '{name}' is a separate plate, so it needs a weld")
            elif panel.joins and self.panels.get(panel.joins) and self.panels[panel.joins].stands_at is not None:
                raise ValueError(f"panel '{name}' cannot be bent from '{panel.joins}', which is a separate flat plate")
            elif not seen:
                if any(joined) or panel.beyond or panel.width is None or panel.stands_at is not None:
                    raise ValueError(f"panel '{name}' comes first, so it needs a width and no 'joins', 'edge', 'bend' or 'beyond'")
            elif {"start_left", "start_right"} & panel.cut.keys():
                raise ValueError(f"panel '{name}' is bent at its start edge, so only its end corners can be cut")
            elif not all(joined) or panel.joins not in seen:
                raise ValueError(f"panel '{name}' needs 'edge', 'bend' and 'joins', which names an earlier panel")
            elif (panel.joins, panel.edge) in used or (panel.edge == "start" and self.panels[panel.joins].joins):
                raise ValueError(f"panel '{name}': the {panel.edge} edge of '{panel.joins}' already has a bend")
            used.add((panel.joins, panel.edge))
            seen.append(name)
        for item in [*self.holes, *self.pressed, *self.faces.values()]:
            if item.panel not in self.panels:
                raise ValueError(f"unknown panel '{item.panel}'")
        for item in (*self.holes, *self.pressed):
            if self.panels[item.panel].stands_at is not None:
                raise ValueError(f"'{item.tag}' is on '{item.panel}': holes and pressed shapes in a separate plate are not covered")
        for item in self.pressed:
            if any((face.panel, face.side) == (item.panel, item.side) for face in self.faces.values()):
                raise ValueError(f"'{item.tag}' would stand out from a tagged face, which has to stay flat")
        for item in self.bend_ribs:
            child = self.panels.get(item.panel)
            if child is None or child.joins is None:
                raise ValueError(f"'{item.tag}' needs a panel that starts with a bend, not '{item.panel}'")
            inside = "top" if child.bend == "up" else "bottom"
            if any(face.panel in (item.panel, child.joins) and face.side == inside for face in self.faces.values()):
                raise ValueError(f"'{item.tag}' would stand out from a tagged face, which has to stay flat")
        for weld in self.welds:
            if len(set(weld.panels)) != 2 or not set(weld.panels) <= self.panels.keys():
                raise ValueError(f"weld '{weld.tag}' needs two different panels of this part")
        tags = [item.tag for item in (*self.holes, *self.pressed, *self.bend_ribs, *self.welds)] + list(self.faces)
        if len(set(tags)) != len(tags):
            raise ValueError("two holes, pressed shapes, welds or faces have the same tag")
        return self

    def formulas(self) -> list[Formula]:
        return [self.thickness, self.inside_radius, *self.at,
                *(value for item in self.panels.values()
                  for value in (item.length, item.width, item.offset, item.angle, *(item.stands_at or ())) if value is not None),
                *(item.contact_width for item in self.welds),
                *(value for item in self.panels.values() for value in item.beyond.values()),
                *(value for item in self.panels.values() for size in item.cut.values() for value in size),
                *((self.relief.width, self.relief.depth) if self.relief else ()),
                *(value for item in self.holes for value in (*item.at, item.diameter, item.length) if value is not None),
                *(value for item in self.pressed for value in (*item.at, item.depth, item.width, item.length, item.wall_angle)
                  if value is not None),
                *(value for item in self.bend_ribs for value in (item.offset, item.reach, item.width))]


def evaluate(formula: Formula, values: dict[str, float]) -> float:
    """Work out ``a - b / 2`` from named dimensions. Only numbers, names, + - * / and brackets are accepted."""
    def walk(node) -> float:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return float(node.value)
        if isinstance(node, ast.Name) and node.id in values:
            return values[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATIONS:
            return OPERATIONS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -walk(node.operand)
        raise ConfigError(f"'{formula}' is not a formula of the declared dimensions.")

    try:
        return walk(ast.parse(str(formula), mode="eval").body)
    except (SyntaxError, ZeroDivisionError) as exc:
        raise ConfigError(f"'{formula}' cannot be worked out: {exc}") from exc


def read_sheet(data: dict, parameters: tuple[str, ...], source) -> Sheet:
    """Check a description when the pack loads, so a misspelled dimension is named before anything is built."""
    sheet = parse(Sheet, data, source)
    known = {*parameters, "t", "R"}
    for formula in sheet.formulas():
        try:
            names = {node.id for node in ast.walk(ast.parse(str(formula), mode="eval")) if isinstance(node, ast.Name)}
        except SyntaxError as exc:
            raise ConfigError(f"{source}: '{formula}' is not a formula.") from exc
        if unknown := names - known:
            raise ConfigError(f"{source}: '{formula}' uses undeclared dimensions {', '.join(sorted(unknown))}.")
    return sheet


def _add(a, b, factor: float = 1.0):
    return tuple(x + factor * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _turn(a, b, degrees: float):
    """Direction ``a`` turned towards the square direction ``b``."""
    c, s = (round(f(math.radians(degrees)), 15) for f in (math.cos, math.sin))
    return tuple(c * x + s * y + 0.0 for x, y in zip(a, b))


def _centroid(outline):
    """Middle of the area of a flat outline."""
    area = x = y = 0.0
    for (a, b), (c, d) in zip(outline, outline[1:] + outline[:1]):
        part = a * d - c * b
        area, x, y = area + part, x + (a + c) * part, y + (b + d) * part
    return x / (3.0 * area), y / (3.0 * area)


def _overlap(first, second) -> bool:
    """Whether two convex outlines share any area. They do unless a line along one of their sides separates them."""
    for outline in (first, second):
        for (a, b), (c, d) in zip(outline, outline[1:] + outline[:1]):
            size = math.hypot(c - a, d - b)
            across = [[((x - a) * (d - b) - (y - b) * (c - a)) / size for x, y in points] for points in (first, second)]
            if min(max(row) for row in across) - max(min(row) for row in across) <= 1e-6:
                return False
    return True


def _apart(polygon, low, high) -> float:
    """Distance from a convex outline to a straight line between two points, or 0 where they meet."""
    def to_line(p, a, b):
        size = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
        along = 0.0 if size < 1e-18 else min(1.0, max(0.0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / size))
        return math.dist(p, (a[0] + along * (b[0] - a[0]), a[1] + along * (b[1] - a[1])))

    def side(a, b, p):
        return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])

    sides = list(zip(polygon, polygon[1:] + polygon[:1]))
    turns = [side(a, b, low) for a, b in sides]
    if min(turns) >= 0.0 or max(turns) <= 0.0 or any(
            side(a, b, low) * side(a, b, high) < 0.0 and side(low, high, a) * side(low, high, b) < 0.0 for a, b in sides):
        return 0.0
    return min(min(to_line(low, a, b), to_line(high, a, b), to_line(a, low, high)) for a, b in sides)


def _shared(a, b) -> float:
    """Volume that two solids have in common."""
    return sum(piece.volume for piece in a.intersect(b) or [])


OUTWARD = {"start": (-1.0, 0.0), "end": (1.0, 0.0), "left": (0.0, 1.0), "right": (0.0, -1.0)}


class _Bend(NamedTuple):
    child: "_Placed"
    tag: str
    parent: "_Placed"
    edge: str
    up: bool
    angle: float
    low: float          # the part of the parent's edge that the bend covers, from the middle of that edge
    high: float
    centre: tuple       # centre of the bend, in the middle of its width
    towards: tuple      # from that centre to the parent panel
    out: tuple          # out of the parent panel


class _Cut(NamedTuple):
    tag: str
    kind: str
    panel: "_Placed"
    along: float
    across: float
    width: float
    half: tuple[float, float]      # half the size along and across the panel


class _Pressing(NamedTuple):
    """A pressed shape: its outline on the panel and its section. Lengths follow the middle of the sheet."""
    cut: _Cut
    top: bool
    depth: float
    angle: float        # slope of the wall, in degrees
    wall: float         # length of the straight part of the wall
    run: float          # width of one sloping side, seen from above


class _BendRib(NamedTuple):
    """A rib across a bend. The section is a V with a round ridge, square to the line of the ridge."""
    tag: str
    bend: _Bend
    offset: float
    reach: float
    width: float
    depth: float        # from the outside of the bend, at its middle, to the ridge
    slope: float        # half the angle of the V, in radians
    line: tuple         # direction of the ridge
    inward: tuple       # from the bend to the ridge
    ridge: tuple        # middle of the ridge, on the outside of the sheet
    top: float          # reach of the ridge on the inside of the sheet
    prints: dict[str, list[tuple[float, float]]]      # panel -> outline on its inner face, as along and across

    def half_width(self, below: float, radius: float) -> float:
        """Half the width of the V at a depth below a ridge of this radius."""
        if below < radius * (1.0 - math.sin(self.slope)):
            return math.sqrt(max(below * (2.0 * radius - below), 0.0))
        return radius / math.cos(self.slope) + (below - radius) * math.tan(self.slope)


class _Notch(NamedTuple):
    tag: str
    panel: "_Placed"
    corner: tuple[float, float]    # where the bend ends
    width: float
    depth: float
    box: tuple[float, float, float, float] | None      # along from, across from, along to, across to


class _Placed:
    """A panel with its size and its position in the bent part. ``o`` is the middle of its start edge, bottom side."""

    def __init__(self, name, length, width, o, u, n, cut=None):
        if length <= 0.0 or width <= 0.0:
            raise ValueError(f"Panel '{name}' has no flat part left: {length:.2f} by {width:.2f} mm.")
        self.name, self.length, self.width, self.o, self.u, self.n = name, length, width, o, u, n
        self.v = _cross(n, u)
        self.cut: dict[str, tuple[float, float]] = cut or {}
        for corner, size in self.cut.items():
            if min(size) <= 0.0:
                raise ValueError(f"The corner cut '{corner}' of panel '{name}' needs two sizes above 0.")
        for edge in OUTWARD:
            low, high = self.reach(edge)
            if high - low < -1e-9:
                raise ValueError(f"The corner cuts of panel '{name}' are longer than its {edge} edge.")
        self.bends: dict[str, tuple[float, float, float]] = {}   # edge -> covered part of it, and the bend angle

    def point(self, along: float, across: float, up: float = 0.0):
        return _add(_add(_add(self.o, self.u, along), self.v, across), self.n, up)

    def edge(self, name: str):
        """Middle of an edge, the direction pointing out of the panel, and the edge length."""
        x, y = OUTWARD[name]
        along, across = (1.0 + x) * self.length / 2.0, y * self.width / 2.0
        out = _add(_add((0.0, 0.0, 0.0), self.u, x), self.v, y)
        return (along, across), self.point(along, across), out, self.width if x else self.length

    def at_edge(self, name: str, sideways: float, inward: float):
        """Point near an edge, as along and across. ``sideways`` runs from the middle of the edge."""
        (along, across), (x, y) = self.edge(name)[0], OUTWARD[name]
        return along - y * sideways - x * inward, across + x * sideways - y * inward

    def reach(self, edge: str) -> tuple[float, float]:
        """The part of an edge that its corner cuts leave, measured from the middle of the edge."""
        half = (self.width if OUTWARD[edge][0] else self.length) / 2.0
        ends = {"start": ("start_left", "start_right"), "end": ("end_right", "end_left"),
                "left": ("end_left", "start_left"), "right": ("start_right", "end_right")}[edge]
        low, high = (self.cut.get(corner, (0.0, 0.0))[1 if OUTWARD[edge][0] else 0] for corner in ends)
        return -half + low, half - high

    def outline(self) -> list[tuple[float, float]]:
        """Corners of the flat panel in order, as along and across."""
        points = []
        for corner, along, across in (("start_right", 0.0, -1), ("end_right", self.length, -1),
                                      ("end_left", self.length, 1), ("start_left", 0.0, 1)):
            a, b = self.cut.get(corner, (0.0, 0.0))
            on_side = (abs(along - a), across * self.width / 2.0)
            on_end = (along, across * (self.width / 2.0 - b))
            pair = [on_end, on_side] if corner in ("start_right", "end_left") else [on_side, on_end]
            points += [pair[0]] if not a else pair
        return [point for i, point in enumerate(points) if math.dist(point, points[i - 1]) > 1e-9]

    def cut_distances(self, along: float, across: float) -> list[float]:
        """How far a point is inside each corner cut."""
        found = []
        for corner, (a, b) in self.cut.items():
            x = along if corner.startswith("start") else self.length - along
            y = self.width / 2.0 + (across if corner.endswith("right") else -across)
            found.append((b * x + a * y - a * b) / math.hypot(a, b))
        return found

    def distances(self, along: float, across: float) -> dict[str, float]:
        return {"start": along, "end": self.length - along,
                "left": self.width / 2.0 - across, "right": self.width / 2.0 + across}


class SheetPart:
    """One description worked out for one set of dimensions."""

    def __init__(self, sheet: Sheet, params: ConceptParameters):
        self.sheet = sheet
        values = {key: value for key, value in params.model_dump().items() if isinstance(value, float)}
        self.t, self.r = evaluate(sheet.thickness, values), evaluate(sheet.inside_radius, values)
        self.value = lambda formula: evaluate(formula, {**values, "t": self.t, "R": self.r})
        self.panels: dict[str, _Placed] = {}
        self.bends: dict[str, _Bend] = {}         # panel -> the bend at its start
        for name, item in sheet.panels.items():
            if item.stands_at is not None:        # its thickness goes towards -Y and its left edge is the upper one
                self.panels[name] = _Placed(name, self.value(item.length), self.value(item.width),
                                            tuple(map(self.value, item.stands_at)), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0),
                                            self._corner_cuts(item))
            elif item.joins is None:
                self.panels[name] = _Placed(name, self.value(item.length), self.value(item.width),
                                            tuple(map(self.value, sheet.at)), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0),
                                            self._corner_cuts(item))
            else:
                self._hang(name, item)
        self.cuts = [self._cut(item) for item in sheet.holes]
        self.pressed = [self._press(item) for item in sheet.pressed]
        self.notches = [notch for bend in self.bends.values() for notch in self._reliefs(bend)]
        self._keep_apart()
        self.bend_ribs = [self._bend_rib(item) for item in sheet.bend_ribs]
        for item in self.bend_ribs:
            for name, gap in self._bend_rib_gaps(item).items():
                if gap <= 1e-9:
                    raise ValueError(f"The rib '{item.tag}' runs into {self.AROUND[name]}.")
        self.weld_centres: dict[str, tuple] = {}
        self.weld_lengths = self._weld_lengths()

    def _corner_cuts(self, item: Panel) -> dict[str, tuple[float, float]]:
        return {corner: (self.value(a), self.value(b)) for corner, (a, b) in item.cut.items()}

    def _hang(self, name: str, item: Panel) -> None:
        parent = self.panels[item.joins]
        _, middle, out, size = parent.edge(item.edge)
        low, high = parent.reach(item.edge)
        width = high - low if item.width is None else self.value(item.width)
        offset = self.value(item.offset) + ((low + high) / 2.0 if item.width is None else 0.0)
        angle, up = self.value(item.angle), item.bend == "up"
        if offset - width / 2.0 < low - 1e-9 or offset + width / 2.0 > high + 1e-9:
            raise ValueError(f"Panel '{name}' is wider than the edge of '{item.joins}' that it hangs on.")
        if not 0.0 < angle < 180.0:
            raise ValueError(f"Panel '{name}': a bend turns through more than 0 and less than 180 degrees, not {angle:g}.")
        # The parent's cross-section turns about the centre of the bend. Its underside is on the outside of an up bend.
        reach = self.r + self.t if up else self.r
        centre = _add(middle, parent.n, reach if up else -reach)
        towards = _add((0.0, 0.0, 0.0), parent.n, -1.0 if up else 1.0)
        radial = _turn(towards, out, angle)
        left, right = (self.value(item.beyond.get(side, 0.0)) for side in ("left", "right"))
        if min(left, right) < 0.0:
            raise ValueError(f"Panel '{name}' cannot reach a negative distance past its bend.")
        placed = _Placed(name, self.value(item.length), width + left + right, _add(centre, radial, reach),
                         _turn(out, _add((0.0, 0.0, 0.0), towards, -1.0), angle),
                         _add((0.0, 0.0, 0.0), radial, -1.0 if up else 1.0), self._corner_cuts(item))
        placed.o = placed.point(0.0, offset + (left - right) / 2.0)
        placed.bends["start"] = ((left - right - width) / 2.0, (left - right + width) / 2.0, angle)
        parent.bends[item.edge] = (offset - width / 2.0, offset + width / 2.0, angle)
        self.panels[name] = placed
        self.bends[name] = _Bend(placed, item.bend_tag or f"{name}_bend", parent, item.edge, up, angle, offset - width / 2.0,
                                 offset + width / 2.0, _add(centre, placed.v, offset), towards, out)

    def _cut(self, item: Hole | Pressed) -> _Cut:
        hole = isinstance(item, Hole)
        panel, (along, across) = self.panels[item.panel], map(self.value, item.at)
        width = self.value(item.diameter if hole else item.width)
        length = width if item.length is None else self.value(item.length)
        if min([*panel.distances(along, across).values(), *panel.cut_distances(along, across)]) <= 0.0:
            raise ValueError(f"{'Hole' if hole else 'Pressed shape'} '{item.tag}' is centred outside panel '{item.panel}'.")
        if width <= 0.0 or (item.length is not None and length <= width):
            raise ValueError(f"'{item.tag}' needs a width above 0, and a slot or rib must be longer than it is wide.")
        half = (length / 2.0, width / 2.0)
        return _Cut(item.tag, item.kind if hole else "pressed", panel, along, across, width,
                    half if item.runs == "along" else half[::-1])

    def _press(self, item: Pressed) -> _Pressing:
        """Work out the section: a bend at the foot, a straight wall and a bend at the shoulder, all at the inside radius."""
        cut, depth, angle = self._cut(item), self.value(item.depth), self.value(item.wall_angle)
        middle = self.r + self.t / 2.0
        if depth <= 0.0 or not 0.0 < angle <= 90.0:
            raise ValueError(f"'{item.tag}' needs a depth above 0 and a wall angle of more than 0 and at most 90 degrees.")
        # A shallow shape is all bend: the wall never reaches the stated slope.
        slope = min(math.radians(angle), math.acos(max(1.0 - depth / (2.0 * middle), -1.0)))
        wall = max(0.0, (depth - 2.0 * middle * (1.0 - math.cos(slope))) / math.sin(slope))
        run = 2.0 * middle * math.sin(slope) + wall * math.cos(slope)
        if run > cut.width / 2.0 + 1e-9:
            raise ValueError(f"'{item.tag}' is too narrow: a depth of {depth:g} mm needs a width of at least {2.0 * run:.2f} mm.")
        return _Pressing(cut, item.side == "top", depth, math.degrees(slope), wall, run)

    @staticmethod
    def _between(first: _Cut, second: _Cut) -> float:
        """Gap between the outlines of two holes or pressed shapes on one panel."""
        apart = (abs(first.along - second.along), abs(first.across - second.across))
        reach = [a + b - (first.width + second.width) / 2.0 for a, b in zip(first.half, second.half)]
        return math.hypot(*(max(gap - size, 0.0) for gap, size in zip(apart, reach))) - (first.width + second.width) / 2.0

    def _pressed_gaps(self, item: _Pressing) -> dict[str, float]:
        """Distances from the outline of a pressed shape to what is around it, where there is something."""
        cut, panel = item.cut, item.cut.panel
        free, bends = self._rims(cut)
        found = {"edge_mm": [rim for _, rim in free], "bend_mm": bends,
                 "hole_mm": [self._between(cut, other) for other in self.cuts if other.panel is panel],
                 "pressed_mm": [self._between(cut, other.cut) for other in self.pressed
                                if other is not item and other.cut.panel is panel]}
        return {name: min(gaps) for name, gaps in found.items() if gaps}

    AROUND = {"edge_mm": "the edge of its panel", "bend_mm": "a bend", "hole_mm": "a hole", "pressed_mm": "another pressed shape"}

    def _keep_apart(self) -> None:
        for item in self.pressed:
            for name, gap in self._pressed_gaps(item).items():
                if gap < -1e-9:
                    raise ValueError(f"The pressed shape '{item.cut.tag}' runs into {self.AROUND[name]}.")

    def _bend_rib(self, item: BendRib) -> _BendRib:
        bend, t, r = self.bends[item.panel], self.t, self.r
        offset, reach, width = map(self.value, (item.offset, item.reach, item.width))
        if min(reach, width) <= 0.0:
            raise ValueError(f"'{item.tag}' needs a reach and a width above 0.")
        half = math.radians(bend.angle) / 2.0
        middle = _turn(bend.towards, bend.out, bend.angle / 2.0)
        inward = _add((0.0, 0.0, 0.0), middle, -1.0)
        # Heights are measured inwards from the outside of the bend, at its middle.
        depth = reach * math.sin(half) + (r + t) * (1.0 - math.cos(half))
        across, up = width / 2.0, depth - r
        slope = math.acos(min(r / math.hypot(up, across), 1.0)) - math.atan2(up, across)
        if up <= 0.0 or slope <= 0.0:
            raise ValueError(f"The rib '{item.tag}' is too small for the inside radius of {r:g} mm. Make it wider or longer.")
        ridge = _add(_add(bend.centre, bend.child.v, offset), middle, r + t - depth)
        found = _BendRib(item.tag, bend, offset, reach, width, depth, slope, bend.out, inward, ridge, 0.0, {})
        # On the inner face the ridge ends further out, because the sheet there is one thickness higher.
        top = (depth + t - (r + t - r * math.cos(half))) / math.sin(half)
        steps = [top * i / 24.0 for i in range(25)]
        halves = [found.half_width((top - s) * math.sin(half), r + t) for s in steps]
        side = [*((s, h) for s, h in zip(steps, halves)), *((s, -h) for s, h in reversed(list(zip(steps, halves))[:-1]))]
        parent, child = bend.parent, bend.child
        centre = (bend.low + bend.high) / 2.0
        # Both panels measure sideways along the same direction, seen from the bend.
        sign = 1.0 if sum(a * b for a, b in zip(child.v, _add(parent.point(*parent.at_edge(bend.edge, 1.0, 0.0)),
                                                             parent.point(*parent.at_edge(bend.edge, 0.0, 0.0)), -1.0))) > 0.0 else -1.0
        start = child.at_edge("start", sum(child.bends["start"][:2]) / 2.0, 0.0)[1]      # middle of the bend
        prints = {parent.name: [parent.at_edge(bend.edge, centre + sign * (offset + y), s) for s, y in side],
                  child.name: [(s, start + offset + y) for s, y in side]}
        line = _turn(bend.out, _add((0.0, 0.0, 0.0), bend.towards, -1.0), bend.angle / 2.0)
        return found._replace(top=top, prints=prints, line=line)

    def _bend_rib_gaps(self, item: _BendRib) -> dict[str, float]:
        found = {"edge_mm": [], "bend_mm": [], "hole_mm": [], "pressed_mm": []}
        sides = [across for _, across in item.prints[item.bend.child.name]]
        size = (max(sides) - min(sides)) / 2.0
        found["edge_mm"].append((item.bend.high - item.bend.low) / 2.0 - abs(item.offset) - size)
        for panel, own in ((item.bend.parent, item.bend.edge), (item.bend.child, "start")):
            outline = item.prints[panel.name]
            for edge in OUTWARD:
                if edge != own:
                    gap = min(panel.distances(*point)[edge] for point in outline)
                    found["bend_mm" if edge in panel.bends else "edge_mm"].append(gap)
            found["edge_mm"] += [min(row) for row in zip(*(panel.cut_distances(*point) for point in outline))]
            for notch in self.notches:
                if notch.panel is panel and notch.box:
                    a, b, c, d = notch.box
                    corners = ((a, b), (c, b), (c, d), (a, d))
                    found["edge_mm"].append(min(_apart(outline, p, q) for p, q in zip(corners, corners[1:] + corners[:1])))
            for name, others in (("hole_mm", self.cuts), ("pressed_mm", [other.cut for other in self.pressed])):
                for cut in others:
                    if cut.panel is panel:
                        x, y = (half - cut.width / 2.0 for half in cut.half)
                        found[name].append(_apart(outline, (cut.along - x, cut.across - y), (cut.along + x, cut.across + y)) - cut.width / 2.0)
            for other in self.bend_ribs:
                if other is not item and panel.name in other.prints:
                    points = other.prints[panel.name]
                    found["pressed_mm"].append(min(_apart(outline, p, q) for p, q in zip(points, points[1:] + points[:1])))
        return {name: min(gaps) for name, gaps in found.items() if gaps}

    def _bend_rib_solids(self, item: _BendRib):
        """The space the tool fills, and the sheet pressed over it. Both follow one V, the second a thickness larger."""
        from build123d import Edge, Face, Solid, Wire

        bend, t, r, across = item.bend, self.t, self.r, item.bend.child.v
        half = math.radians(bend.angle) / 2.0
        outer = r + t
        far = item.reach + (2.0 * t + 1.0) / math.sin(half)      # beyond the end of the ridge on both panels
        length = 4.0 * (far + outer)

        def prism(extra):
            origin = _add(_add(item.ridge, item.inward, extra), item.line, -length / 2.0)
            radius, deep = r + extra, item.depth + extra + 1.0

            def at(side, below):
                return _add(_add(origin, across, side), item.inward, -below)

            x, z = radius * math.cos(item.slope), radius * (1.0 - math.sin(item.slope))
            wide = item.half_width(deep, radius)
            return Solid.extrude(Face(Wire([
                Edge.make_three_point_arc(at(-x, z), at(0.0, 0.0), at(x, z)), Edge.make_line(at(x, z), at(wide, deep)),
                Edge.make_line(at(wide, deep), at(-wide, deep)), Edge.make_line(at(-wide, deep), at(-x, z))])),
                tuple(length * value for value in item.line))

        def rim(degrees, along=0.0):
            start = _add(_add(bend.centre, across, item.offset - 2.0 * (item.width + length)),
                         _turn(bend.towards, bend.out, degrees), outer)
            return _add(start, _turn(bend.out, _add((0.0, 0.0, 0.0), bend.towards, -1.0), degrees), along)

        inside = Solid.extrude(Face(Wire([
            Edge.make_line(rim(0.0, -far), rim(0.0)), Edge.make_three_point_arc(rim(0.0), rim(bend.angle / 2.0), rim(bend.angle)),
            Edge.make_line(rim(bend.angle), rim(bend.angle, far)), Edge.make_line(rim(bend.angle, far), rim(0.0, -far))])),
            tuple(4.0 * (item.width + length) * value for value in across))
        tool, over = prism(0.0), prism(t).intersect(inside).solids()[0]
        return tool, over

    def _press_bend_rib(self, whole, item: _BendRib):
        tool, over = self._bend_rib_solids(item)
        local = self._bent_pair(item.bend)
        if abs(_shared(over, whole) - _shared(over, local)) > 1e-3 \
                or abs(_shared(tool, whole) - _shared(tool, local)) > 1e-3:
            raise ValueError(f"The rib '{item.tag}' runs into another panel.")
        shaped = whole.cut(tool).fuse(over.cut(tool)).clean()
        if len(shaped.solids()) != 1 or not shaped.is_valid:
            raise ValueError(f"The rib '{item.tag}' does not leave one valid solid.")
        return shaped

    def _bent_pair(self, bend: _Bend):
        return self._panel_solid(bend.parent).fuse(self._bend_solid(bend), self._panel_solid(bend.child)).clean()

    def _bend_rib_stretch(self, item: _BendRib) -> tuple[float, float]:
        """Average growth of the sheet's area, and growth of its length straight across the rib at the bend."""
        tool, over = self._bend_rib_solids(item)
        area = over.cut(tool).volume / _shared(over, self._bent_pair(item.bend)) - 1.0
        path = 2.0 * (self.r * (math.pi / 2.0 - item.slope) + (item.depth - self.r * (1.0 - math.sin(item.slope))) / math.cos(item.slope))
        return area, path / item.width - 1.0

    def _reliefs(self, bend: _Bend):
        """Notches in both panels of a bend, where it stops short of the edge or meets a bend round the corner.

        A side that needs a notch and has none is reported with no width and no depth, so the forming check fails.
        """
        relief = self.sheet.relief
        width, depth = (self.value(relief.width), self.value(relief.depth)) if relief else (0.0, 0.0)
        if relief and min(width, depth) <= 0.0:
            raise ValueError("A bend relief needs a width and a depth above 0.")
        sides = []
        for panel, edge, number in ((bend.parent, bend.edge, 1), (bend.child, "start", 3)):
            (first, last), (low, high, _) = panel.reach(edge), panel.bends[edge]
            sides += [(panel, edge, number, -1.0, low - first, low), (panel, edge, number + 1, 1.0, last - high, high)]
        for panel, edge, number, side, gap, end in sides:
            tag = f"{bend.tag}_relief_{number}"
            if gap <= 1e-9:
                corner = panel.at_edge(edge, end, 0.0)
                if number < 3 and self._bends_touching(panel, (*corner, *corner), edge):
                    yield _Notch(tag, panel, panel.at_edge(edge, end, 0.0), 0.0, 0.0, None)
                continue
            if relief is None:
                yield _Notch(tag, panel, panel.at_edge(edge, end, 0.0), 0.0, 0.0, None)
                continue
            points = [panel.at_edge(edge, end, 0.0), panel.at_edge(edge, end + side * min(width, gap), depth)]
            box = (*map(min, zip(*points)), *map(max, zip(*points)))
            if self._bends_touching(panel, box, edge) or box[0] < -1e-9 or box[2] > panel.length + 1e-9 \
                    or max(-box[1], box[3]) > panel.width / 2.0 + 1e-9:
                raise ValueError(f"The relief '{tag}' cuts into another bend or right across panel '{panel.name}'.")
            yield _Notch(tag, panel, panel.at_edge(edge, end, 0.0), width, depth, box)

    @staticmethod
    def _bends_touching(panel: _Placed, box, own: str) -> bool:
        for edge, (low, high, _) in panel.bends.items():
            if edge == own:
                continue
            (a, b), (c, d) = panel.at_edge(edge, low, 0.0), panel.at_edge(edge, high, 0.0)
            if box[0] <= max(a, c) + 1e-9 and box[2] >= min(a, c) - 1e-9 \
                    and box[1] <= max(b, d) + 1e-9 and box[3] >= min(b, d) - 1e-9:
                return True
        return False

    def _block(self, panel, along, across, length, width, low, height):
        from build123d import Plane, Solid
        return Solid.make_box(length, width, height, Plane(panel.point(along, across, low), x_dir=panel.u, z_dir=panel.n))

    def _panel_solid(self, panel: _Placed):
        from build123d import Face, Solid, Wire

        if panel.cut:
            outline = Face(Wire.make_polygon([panel.point(*corner) for corner in panel.outline()], close=True))
            piece = Solid.extrude(outline, tuple(self.t * value for value in panel.n))
        else:
            piece = self._block(panel, 0.0, -panel.width / 2.0, panel.length, panel.width, 0.0, self.t)
        for notch in self.notches:
            if notch.panel is panel and notch.box:
                a, b, c, d = notch.box
                piece = piece.cut(self._block(panel, a, b, c - a, d - b, -self.t, 3.0 * self.t))
        for item in self.pressed:
            if item.cut.panel is panel:
                piece = self._cut_through(piece, item.cut).fuse(*self._pressed_solids(item)).clean()
        return piece

    def _bend_solid(self, bend: _Bend):
        from build123d import Axis, Face, Plane, Solid

        section = Face.make_rect(bend.high - bend.low, self.t, Plane(
            _add(bend.centre, bend.towards, self.r + self.t / 2.0), x_dir=bend.child.v, z_dir=bend.out))
        return Solid.revolve(section, bend.angle, Axis(bend.centre, _cross(bend.towards, bend.out)))

    def _cut_through(self, whole, cut: _Cut):
        from build123d import Plane, Solid

        (x, y), r = cut.half, cut.width / 2.0
        for along, across in {(cut.along + i * (x - r), cut.across + i * (y - r)) for i in (-1, 1)}:
            whole = whole.cut(Solid.make_cylinder(r, 3.0 * self.t, Plane(
                cut.panel.point(along, across, -self.t), z_dir=cut.panel.n)))
        if x != y:
            i, j = (x - r, y) if x > y else (x, y - r)
            whole = whole.cut(self._block(cut.panel, cut.along - i, cut.across - j, 2.0 * i, 2.0 * j, -self.t, 3.0 * self.t))
        return whole

    def _pressed_solids(self, item: _Pressing) -> list:
        """The displaced sheet. Half the section is pushed along the rib and turned round each end."""
        from build123d import Axis, Edge, Face, Solid, Wire

        cut, panel, t, r = item.cut, item.cut.panel, self.t, self.r
        slope, half = math.radians(item.angle), cut.width / 2.0
        shoulder = half - item.run
        core = max(cut.half) - half
        d, e = (panel.u, panel.v) if cut.half[0] >= cut.half[1] else (panel.v, panel.u)
        middle = panel.point(cut.along, cut.across)

        def section(shift: float, side: float):
            def at(x, z):
                return _add(_add(_add(middle, d, shift), e, side * x), panel.n, z if item.top else t - z)

            def foot(radius, angle):
                return at(half - radius * math.sin(angle), t + r - radius * math.cos(angle))

            def head(radius, angle):
                return at(shoulder + radius * math.sin(angle), item.depth - r + radius * math.cos(angle))

            edges = []
            for low, high, level in ((r + t, r, item.depth), (r, r + t, item.depth + t)):
                edges.append(Edge.make_three_point_arc(foot(low, 0.0), foot(low, slope / 2.0), foot(low, slope)))
                if item.wall > 1e-9:
                    edges.append(Edge.make_line(foot(low, slope), head(high, slope)))
                edges.append(Edge.make_three_point_arc(head(high, slope), head(high, slope / 2.0), head(high, 0.0)))
                if shoulder > 1e-9:
                    edges.append(Edge.make_line(at(shoulder, level), at(0.0, level)))
            edges += [Edge.make_line(at(0.0, item.depth), at(0.0, item.depth + t)), Edge.make_line(at(half, 0.0), at(half, t))]
            return Face(Wire(edges))

        if core < 1e-9:
            return [Solid.revolve(section(0.0, 1.0), 360.0, Axis(middle, panel.n))]
        solids = [Solid.extrude(section(-core, side), tuple(2.0 * core * value for value in d)) for side in (1.0, -1.0)]
        for end in (1.0, -1.0):
            solids.append(Solid.revolve(section(end * core, 1.0), 180.0,
                                        Axis(_add(middle, d, end * core), _cross(e, tuple(end * value for value in d)))))
        return solids

    def stretch(self, item: _Pressing) -> float:
        """How much longer the middle of the sheet becomes, as a fraction of the area it covers. An average over the shape."""
        half, core, slope = item.cut.width / 2.0, max(item.cut.half) - item.cut.width / 2.0, math.radians(item.angle)
        arcs = 2.0 * (self.r + self.t / 2.0) * slope
        side, shoulder = arcs + item.wall, half - item.run
        # Each sloping side is symmetric about its own middle, so its area when turned follows from that middle.
        area = 4.0 * core * (side + shoulder) + math.pi * (2.0 * side * (half - item.run / 2.0) + shoulder ** 2)
        return area / (4.0 * core * half + math.pi * half ** 2) - 1.0

    def _weld_lengths(self) -> dict[str, float]:
        """Contact area of each weld over the sheet thickness. Panels may only touch where a weld joins them."""
        from build123d import CenterOf

        solids = {name: self._panel_solid(panel) for name, panel in self.panels.items()} if len(self.panels) > 1 else {}
        welds, names, found = {frozenset(item.panels): item.tag for item in self.sheet.welds}, list(solids), {}
        widths = {item.tag: self.value(item.contact_width) for item in self.sheet.welds}
        for i, first in enumerate(names):
            for second in names[i + 1:]:
                a, b, tag = solids[first], solids[second], welds.get(frozenset((first, second)))
                touching = a.distance_to(b) < 1e-6
                if touching and tag is None:
                    raise ValueError(f"Panels '{first}' and '{second}' run into each other or touch without a weld.")
                if tag is None:
                    continue
                joined = a.fuse(b)
                contact = (a.area + b.area - joined.area) / 2.0 if touching else 0.0
                if joined.volume < (a.volume + b.volume) * (1.0 - 1e-6):
                    raise ValueError(f"The welded panels '{first}' and '{second}' run into each other.")
                if contact < 1e-3:
                    raise ValueError(f"The weld '{tag}' has nothing to join: '{first}' and '{second}' share no surface.")
                found[tag] = contact / widths[tag]
                # The faces that vanish in the join are the contact, once from each panel.
                moment = [sum(sign * face.area * getattr(face.center(CenterOf.MASS), axis)
                              for shape, sign in ((a, 1.0), (b, 1.0), (joined, -1.0)) for face in shape.faces()) for axis in "XYZ"]
                self.weld_centres[tag] = tuple(round(value / (2.0 * contact), 6) for value in moment)
        return {item.tag: found[item.tag] for item in self.sheet.welds}

    def solid(self):
        from build123d import BuildPart, insert

        pieces = []
        for name, panel in self.panels.items():
            pieces.append(self._panel_solid(panel))
            if bend := self.bends.get(name):
                pieces.append(self._bend_solid(bend))
        whole = pieces[0].fuse(*pieces[1:]).clean() if len(pieces) > 1 else pieces[0]
        expected = sum(piece.volume for piece in pieces)
        if len(whole.solids()) != 1 or abs(whole.volume - expected) > 1e-6 * expected:
            raise ValueError("Two panels of this part run into each other when it is bent.")
        for item in self.bend_ribs:
            whole = self._press_bend_rib(whole, item)
        for cut in self.cuts:
            whole = self._cut_through(whole, cut)
        with BuildPart() as part:
            insert(whole)
        return part

    def _rims(self, cut: _Cut) -> tuple[list[tuple[float, float]], list[float]]:
        """Distances from a hole or pressed shape to every free edge, from its middle and its rim, and from its rim to every bend."""
        panel = cut.panel
        # A bolt can sit anywhere along a slot, so its centre is measured from the nearest end of that travel.
        core = [half - cut.width / 2.0 for half in cut.half]
        travel = {"start": core[0], "end": core[0], "left": core[1], "right": core[1]}
        reach = {"start": cut.half[0], "end": cut.half[0], "left": cut.half[1], "right": cut.half[1]}
        distances = panel.distances(cut.along, cut.across)
        # An edge that a bend covers only in part still has a free part, so it counts as both.
        free = [(distances[edge] - travel[edge], distances[edge] - reach[edge]) for edge in distances
                if edge not in panel.bends or panel.bends[edge][1] - panel.bends[edge][0] < panel.reach(edge)[1] - panel.reach(edge)[0] - 1e-9]
        slanted = min(panel.cut_distances(cut.along + i * core[0], cut.across + i * core[1]) for i in (-1, 1))
        free += [(gap, gap - cut.width / 2.0) for gap in slanted]
        for notch in self.notches:
            if notch.panel is panel and notch.box:
                a, b, c, d = notch.box
                gap = math.hypot(max(a - cut.along - core[0], cut.along - core[0] - c, 0.0),
                                 max(b - cut.across - core[1], cut.across - core[1] - d, 0.0))
                free.append((gap, gap - cut.width / 2.0))
        return free, [distances[edge] - reach[edge] for edge in distances if edge in panel.bends]

    def _plates_beside(self, panel: _Placed, centre, core) -> list[float]:
        """Distance from a bolt, anywhere along its slot, to the near face of each separate plate welded to its panel."""
        found = []
        for weld in self.sheet.welds:
            other = next((name for name in weld.panels if name != panel.name), None)
            if panel.name in weld.panels and self.sheet.panels[other].stands_at is not None:
                plate = self.panels[other]
                for i in (-1, 1):
                    point = _add(panel.point(centre[0] + i * core[0], centre[1] + i * core[1]), plate.o, -1.0)
                    level = sum(a * b for a, b in zip(point, plate.n))
                    found.append(max(-level, level - self.t, 0.0))
        return found

    def features(self) -> list[Feature]:
        found = []
        for cut in self.cuts:
            panel, centre = cut.panel, (cut.along, cut.across)
            core = [half - cut.width / 2.0 for half in cut.half]
            distances = panel.distances(*centre)
            travel = {"start": core[0], "end": core[0], "left": core[1], "right": core[1]}
            bends = [edge for edge in distances if edge in panel.bends]
            free, to_bends = self._rims(cut)
            others = [math.hypot(*(max(abs(p - q) - i - (half - other.width / 2.0), 0.0) for p, q, i, half in
                                   zip(centre, (other.along, other.across), core, other.half))) for other in self.cuts
                      if other is not cut and other.panel is panel and other.kind == cut.kind == "bolt_hole"]
            measures = {}
            if free:
                measures.update(edge_mm=min(rim for _, rim in free), centre_to_edge_mm=min(middle for middle, _ in free))
            if bends:
                measures["bend_mm"] = min(to_bends)
                # Past 90 degrees the next panel leans over the hole, so its distance says nothing about the tool.
                if all(panel.bends[edge][2] <= 90.0 for edge in bends):
                    measures["tool_mm"] = min([min(distances[edge] - travel[edge] for edge in bends) + self.r,
                                               *self._plates_beside(panel, centre, core)])
            if others:
                measures["spacing_mm"] = min(others)
            if cut.half[0] != cut.half[1]:
                measures["slot_length_mm"] = 2.0 * max(cut.half)
            found.append(Feature(tag=cut.tag, kind=cut.kind, position_mm=panel.point(*centre, self.t / 2.0), axis=panel.n,
                                 size_mm=cut.width, measures=measures))
        for name, bend in self.bends.items():
            middle = _add(bend.centre, _turn(bend.towards, bend.out, bend.angle / 2.0), self.r + self.t / 2.0)
            found.append(Feature(tag=bend.tag, kind="bend", position_mm=middle, axis=self.panels[name].v, size_mm=self.r))
        # A tapered flange is only as good as its shortest side, because the press tool has to hold all of the bend.
        found += [Feature(tag=f"{name}_flange", kind="flange", position_mm=panel.point(panel.length / 2.0, 0.0, self.t / 2.0),
                          axis=panel.u, size_mm=min(high - low for low, high in (panel.reach("left"), panel.reach("right"))))
                  for name, panel in self.panels.items() if self.sheet.panels[name].stands_at is None]
        for bend in self.bends.values():
            for notch in self.notches:
                if notch.tag.startswith(f"{bend.tag}_relief_"):
                    found.append(Feature(tag=notch.tag, kind="relief", axis=notch.panel.n, size_mm=notch.width,
                                         position_mm=notch.panel.point(*notch.corner, self.t / 2.0),
                                         measures={"depth_mm": notch.depth}))
        for item in self.pressed:
            level = self.t / 2.0 + (item.depth if item.top else -item.depth)
            found.append(Feature(tag=item.cut.tag, kind="pressed", axis=item.cut.panel.n, size_mm=item.cut.width,
                                 position_mm=item.cut.panel.point(item.cut.along, item.cut.across, level),
                                 measures={"depth_mm": item.depth, "length_mm": 2.0 * max(item.cut.half),
                                           "stretch_pct": round(100.0 * self.stretch(item), 3), **self._pressed_gaps(item)}))
        for item in self.bend_ribs:
            area, across = self._bend_rib_stretch(item)
            found.append(Feature(tag=item.tag, kind="bend_rib", axis=item.line, size_mm=item.width,
                                 position_mm=_add(item.ridge, item.inward, self.t / 2.0),
                                 measures={"reach_mm": item.reach, "depth_mm": item.depth, "stretch_pct": round(100.0 * area, 3),
                                           "across_pct": round(100.0 * across, 3), **self._bend_rib_gaps(item)}))
        for weld in self.sheet.welds:
            panel = self.panels[weld.panels[0]]
            found.append(Feature(tag=weld.tag, kind="weld", axis=panel.n, size_mm=self.weld_lengths[weld.tag],
                                 position_mm=self.weld_centres[weld.tag]))
        return found

    def regions(self) -> list[TaggedRegion]:
        def region(tag, panel, along, across, half_u, half_v, low, high, centre, normal=None):
            corners = [panel.point(along + i * (half_u + 0.5), across + j * (half_v + 0.5), k)
                       for i in (-1, 1) for j in (-1, 1) for k in (low - 0.2, high + 0.2)]
            return TaggedRegion(tag=tag, entity_type="face", centroid_mm=panel.point(along, across, centre), normal=normal,
                                bbox_min_mm=tuple(map(min, zip(*corners))), bbox_max_mm=tuple(map(max, zip(*corners))))

        found = []
        for tag, item in self.sheet.faces.items():
            panel, level = self.panels[item.panel], self.t if item.side == "top" else 0.0
            found.append(region(tag, panel, panel.length / 2.0, 0.0, panel.length / 2.0, panel.width / 2.0, level, level, level,
                                panel.n if item.side == "top" else _add((0, 0, 0), panel.n, -1.0)))
            if panel.cut:
                found[-1].centroid_mm = panel.point(*_centroid(panel.outline()), level)
        return found + [region(cut.tag, cut.panel, cut.along, cut.across, *cut.half, 0.0, self.t, self.t / 2.0)
                        for cut in self.cuts]

    def flat(self, k_factor: float) -> dict:
        """Unfold the part. Each bend becomes a strip as long as its neutral line. A separate plate is its own blank."""
        placed, strips = {}, []
        plates = {name: panel for name, panel in self.panels.items() if self.sheet.panels[name].stands_at is not None}
        blank = {name: panel for name, panel in self.panels.items() if name not in plates}
        for name, panel in blank.items():
            bend = self.bends.get(name)
            if bend is None:
                placed[name] = ((0.0, 0.0), (1.0, 0.0))
                continue
            strip = math.radians(bend.angle) * (self.r + k_factor * self.t)
            frame = placed[bend.parent.name]
            _, (ux, uy) = frame
            x, y = OUTWARD[bend.edge]
            out = (x * ux - y * uy, x * uy + y * ux)
            middle = self._flat_point(frame, *bend.parent.at_edge(bend.edge, (bend.low + bend.high) / 2.0, 0.0))
            width, (low, high, _) = bend.high - bend.low, panel.bends["start"]
            # The bend is off the middle of a panel that reaches further past one end of it.
            placed[name] = (self._flat_point((middle, out), strip, (low + high) / 2.0), out)
            strips.append((bend, strip, self._corners((middle, out), strip, width),
                           self._flat_point((middle, out), strip / 2.0, -width / 2.0),
                           self._flat_point((middle, out), strip / 2.0, width / 2.0)))
        areas = {**{name: [self._flat_point(placed[name], *corner) for corner in panel.outline()]
                    for name, panel in blank.items()},
                 **{bend.tag: corners for bend, _, corners, *_ in strips}}
        boxes = {name: (min(x for x, _ in c), min(y for _, y in c), max(x for x, _ in c), max(y for _, y in c))
                 for name, c in areas.items()}
        names = list(boxes)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if _overlap(areas[a], areas[b]):
                    raise ValueError(f"'{a}' and '{b}' overlap in the flat sheet, so this part cannot be cut from one blank.")
        low = [min(box[i] for box in boxes.values()) for i in (0, 1)]
        high = [max(box[i] for box in boxes.values()) for i in (2, 3)]

        def shift(panel, along, across):
            return moved(self._flat_point(placed[panel.name], along, across))

        def moved(point):
            return (round(point[0] - low[0], 4), round(point[1] - low[1], 4))

        return {
            "k_factor": k_factor,
            "blank_mm": [round(high[0] - low[0], 3), round(high[1] - low[1], 3)],
            "panels": {name: [moved(p) for p in areas[name]] for name in blank},
            "bends": [{"tag": bend.tag, "direction": "up" if bend.up else "down", "angle_deg": bend.angle,
                       "inside_radius_mm": self.r, "strip_mm": round(strip, 4), "strip": [moved(p) for p in corners],
                       "line": [moved(a), moved(b)]} for bend, strip, corners, a, b in strips],
            "reliefs": [{"tag": notch.tag, "outline": [shift(notch.panel, x, y) for x, y in
                                                       ((a, b), (c, b), (c, d), (a, d))]}
                        for notch in self.notches if notch.box for a, b, c, d in [notch.box]],
            "holes": [{"tag": cut.tag, "centre": shift(cut.panel, cut.along, cut.across), "diameter_mm": cut.width,
                       **({"slot_ends": [shift(cut.panel, cut.along + i * (cut.half[0] - cut.width / 2.0),
                                               cut.across + i * (cut.half[1] - cut.width / 2.0)) for i in (-1, 1)]}
                          if cut.half[0] != cut.half[1] else {})} for cut in self.cuts],
            # Only the outline is marked. The blank is not made larger for metal that the press draws in.
            "pressed": [{"tag": item.cut.tag, "side": "top" if item.top else "bottom", "depth_mm": item.depth,
                         "width_mm": item.cut.width, "centre": shift(item.cut.panel, item.cut.along, item.cut.across),
                         "ends": [shift(item.cut.panel, item.cut.along + i * (item.cut.half[0] - item.cut.width / 2.0),
                                        item.cut.across + i * (item.cut.half[1] - item.cut.width / 2.0)) for i in (-1, 1)]}
                        for item in self.pressed],
            "bend_ribs": [{"tag": item.tag, "outlines": {name: [moved(self._flat_point(placed[name], *point)) for point in outline]
                                                         for name, outline in item.prints.items()}} for item in self.bend_ribs],
            **({"plates": {name: {"blank_mm": [round(panel.length, 3), round(panel.width, 3)],
                                  "outline": [(round(x, 4), round(y + panel.width / 2.0, 4)) for x, y in panel.outline()]}
                           for name, panel in plates.items()}} if plates else {}),
        }

    @staticmethod
    def _flat_point(frame, along, across):
        (x, y), (ux, uy) = frame
        return (x + along * ux - across * uy, y + along * uy + across * ux)

    def _corners(self, frame, length, width):
        return [self._flat_point(frame, a, b) for a, b in
                ((0.0, -width / 2.0), (length, -width / 2.0), (length, width / 2.0), (0.0, width / 2.0))]


def sheet_builder(sheet: Sheet):
    """A builder with the same result as a hand-written template."""
    def build(params: ConceptParameters):
        part = SheetPart(sheet, params)
        return part.solid(), part.features(), part.regions()
    return build


def flat_report(sheet: Sheet, params: ConceptParameters, k_factor: float | None) -> dict:
    """Flat pattern at the stated K-factor. Without one, only the range of blank sizes is known."""
    part = SheetPart(sheet, params)
    if k_factor is not None and not 0.0 < k_factor <= 0.5:
        raise ConfigError(f"K-factor {k_factor:g} is outside 0 to 0.5.")
    low, high = (part.flat(k)["blank_mm"] for k in K_RANGE)
    return {
        "concept_id": params.concept_id, "units": "mm",
        "status": "CALCULATED" if k_factor is not None else "NOT_EVALUATED",
        "welds": [{"tag": item.tag, "panels": list(item.panels), "length_mm": round(part.weld_lengths[item.tag], 3)}
                  for item in sheet.welds],
        "note": None if k_factor is not None else
                "No K-factor is stated for this sheet and press, so the blank size is only a range.",
        "blank_range_mm": {"k_factor": [round(k, 3) for k in K_RANGE], "low": low, "high": high},
        # A flat plate has no bends, so its size does not depend on the K-factor.
        **({"plates": plates} if (plates := part.flat(K_RANGE[0]).get("plates")) else {}),
        "flat": part.flat(k_factor) if k_factor is not None else None,
    }
