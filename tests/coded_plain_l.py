"""The plain L drawn in code. It is the independent check of the same part described as a sheet."""

from build123d import Axis, BuildLine, BuildPart, BuildSketch, Cylinder, Locations, Mode, Plane, Polyline, extrude, fillet, make_face

from core.features import Feature
from families.formed_bolted_bracket.templates import _bend, _flange, _hole
from schemas.pipeline import ConceptParameters, TaggedRegion


def build_plain_l(params: ConceptParameters) -> tuple[BuildPart, list[Feature], list[TaggedRegion]]:
    """Build a plain L: a base with a row of bolt holes and one upright. The outer face of the upright is at x = 0."""
    t, r_in = params.thickness_mm, params.inside_bend_radius_mm
    length, width, height = params.base_length_mm, params.base_width_mm, params.height_mm
    x_bolt, y_bolt, d = t + params.bolt_from_upright_mm, params.bolt_spacing_mm / 2.0, params.bolt_hole_dia_mm
    bolts = (("bolt_hole_left", -y_bolt), ("bolt_hole_right", y_bolt))

    with BuildPart() as bp:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline((0.0, 0.0), (length, 0.0), (length, t), (t, t), (t, height), (0.0, height), close=True)
            make_face()
        extrude(amount=width / 2.0, both=True)
        # One bend: the inside and outside radius share a centre, so the sheet keeps its thickness.
        for x, z, radius in ((t, t, r_in), (0.0, 0.0, r_in + t)):
            edge = min(bp.edges().filter_by(Axis.Y), key=lambda e: abs(e.center().X - x) + abs(e.center().Z - z))
            fillet(edge, radius)
        for _, y in bolts:
            with Locations((x_bolt, y, 0.0)):
                Cylinder(radius=d / 2.0, height=t * 4.0, mode=Mode.SUBTRACT)

    # The base bend starts at the inside radius, measured from the inner face of the upright.
    centre_to_edge = min(length - x_bolt, width / 2.0 - y_bolt)
    bend_start = t + r_in
    features = [
        *(_hole(tag, "bolt_hole", (x_bolt, y, t / 2.0), d, edge_mm=centre_to_edge - d / 2.0,
                bend_mm=x_bolt - bend_start - d / 2.0, tool_mm=x_bolt - t,
                centre_to_edge_mm=centre_to_edge, spacing_mm=2.0 * y_bolt) for tag, y in bolts),
        _bend("base_bend", (t / 2.0, 0.0, t / 2.0), r_in),
        _flange("base_flange", ((bend_start + length) / 2.0, 0.0, t / 2.0), length - bend_start),
        _flange("upright_flange", (t / 2.0, 0.0, (bend_start + height) / 2.0), height - bend_start, axis=(0.0, 0.0, 1.0)),
    ]

    half, r = width / 2.0 + 0.5, d / 2.0 + 0.5
    regions = [
        TaggedRegion(tag="base_bottom", entity_type="face", centroid_mm=((bend_start + length) / 2.0, 0.0, 0.0),
                     normal=(0.0, 0.0, -1.0), bbox_min_mm=(bend_start - 0.5, -half, -0.2),
                     bbox_max_mm=(length + 0.5, half, 0.2)),
        *(TaggedRegion(tag=tag, entity_type="face", centroid_mm=(x_bolt, y, t / 2.0),
                       bbox_min_mm=(x_bolt - r, y - r, -0.2), bbox_max_mm=(x_bolt + r, y + r, t + 0.2))
          for tag, y in bolts),
        TaggedRegion(tag="upright_outer_face", entity_type="face", centroid_mm=(0.0, 0.0, (bend_start + height) / 2.0),
                     normal=(-1.0, 0.0, 0.0), bbox_min_mm=(-0.2, -half, bend_start - 0.5),
                     bbox_max_mm=(0.2, half, height + 0.5)),
    ]
    return bp, features, regions
