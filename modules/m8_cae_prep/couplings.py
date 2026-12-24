"""Select the mesh nodes that each interface couples. Shared by the M5 screen and the M8 mesh."""

from __future__ import annotations

import math

import gmsh
import numpy as np

from schemas.pipeline import Interface, TaggedRegion


def surfaces_in(region: TaggedRegion) -> list[int]:
    """Surfaces that a region selects in the open Gmsh model."""
    found = [tag for _, tag in gmsh.model.getEntitiesInBoundingBox(*region.bbox_min_mm, *region.bbox_max_mm, dim=2)]
    if region.normal is None or max(map(abs, region.normal)) > 1.0 - 1e-9:
        return found
    # The box round a tilted face also holds hole walls and other faces, so keep only the surfaces in its plane.
    normal, kept = np.asarray(region.normal, dtype=float), []
    for surface in found:
        if gmsh.model.getType(2, surface).lower() != "plane":
            continue
        low, high = gmsh.model.getParametrizationBounds(2, surface)
        facing = np.asarray(gmsh.model.getNormal(surface, [(a + b) / 2.0 for a, b in zip(low, high)]), dtype=float)
        offset = np.asarray(gmsh.model.occ.getCenterOfMass(2, surface)) - region.centroid_mm
        if abs(abs(float(facing @ normal)) - 1.0) < 1e-6 and abs(float(offset @ normal)) < 0.05:
            kept.append(surface)
    return kept


def face_normal(region: TaggedRegion) -> np.ndarray:
    """Unit normal of a flat clamp face. The hole axis is square to it."""
    normals = []
    for surface in surfaces_in(region):
        if gmsh.model.getType(2, surface).lower() == "plane":
            low, high = gmsh.model.getParametrizationBounds(2, surface)
            middle = [(a + b) / 2.0 for a, b in zip(low, high)]
            normals.append(np.round(np.asarray(gmsh.model.getNormal(surface, middle), dtype=float), 12))
    if not normals:
        raise ValueError(f"Clamp face '{region.tag}' has no flat surface in the CAD model.")
    if any(abs(abs(float(normals[0] @ other)) - 1.0) > 1e-6 for other in normals[1:]):
        raise ValueError(f"Clamp face '{region.tag}' covers surfaces that are not parallel.")
    return normals[0]


def within_clamp(points: np.ndarray, centre, axis: np.ndarray, radius: float) -> np.ndarray:
    """Points no further than the clamp radius from the hole axis."""
    offset = np.asarray(points, dtype=float).reshape(-1, 3) - np.asarray(centre, dtype=float)
    radial = offset - np.outer(offset @ axis, axis)
    # CAD-imprinted circle nodes can exceed the analytic radius by roundoff.
    return (radial ** 2).sum(axis=1) <= radius ** 2 + max(1e-10, radius ** 2 * 1e-10)


def check_clamp_areas(interfaces: list[Interface], regions: dict[str, TaggedRegion]) -> None:
    """Refuse missing regions and clamp rings that overlap on one face, before any meshing."""
    for item in interfaces:
        if item.role in {"datum", "keep_out"}:
            continue
        for tag in filter(None, (item.region_tag, item.clamp_face)):
            if tag not in regions:
                raise ValueError(f"Interface '{item.id}' needs region '{tag}', which this concept does not have.")
    clamped = [item for item in interfaces if item.clamp_radius_mm]
    for index, first in enumerate(clamped):
        for second in clamped[index + 1:]:
            distance = math.dist(regions[first.region_tag].centroid_mm, regions[second.region_tag].centroid_mm)
            if first.clamp_face == second.clamp_face and distance < first.clamp_radius_mm + second.clamp_radius_mm:
                raise ValueError(f"Clamp areas of '{first.id}' and '{second.id}' overlap: centres are {distance:g} mm "
                                 f"apart, but the clamp radii add up to "
                                 f"{first.clamp_radius_mm + second.clamp_radius_mm:g} mm.")


def coupled_nodes(interface: Interface, regions: dict[str, TaggedRegion], region_nodes: dict[str, set[int]],
                  coordinates) -> set[int]:
    """Nodes that move with one interface. ``coordinates`` maps a node to its position."""
    nodes = set(region_nodes.get(interface.region_tag, ()))
    if not nodes:
        raise ValueError(f"Interface '{interface.id}': region '{interface.region_tag}' has no mesh nodes.")
    if interface.clamp_radius_mm:
        face = sorted(region_nodes.get(interface.clamp_face, ()))
        ring = within_clamp([coordinates[node] for node in face], regions[interface.region_tag].centroid_mm,
                            face_normal(regions[interface.clamp_face]), interface.clamp_radius_mm) if face else []
        clamped = {node for node, inside in zip(face, ring) if inside}
        if not clamped - nodes:
            raise ValueError(f"Interface '{interface.id}': no mesh nodes on '{interface.clamp_face}' within "
                             f"{interface.clamp_radius_mm:g} mm of the hole axis.")
        nodes |= clamped
    return nodes
