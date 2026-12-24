"""Locate raw surface peaks relative to idealized rigid clamp boundaries.

Proximity is diagnostic only. It cannot establish a singularity or convergence.
"""
from __future__ import annotations
import math
import re


def diagnose(mesh, values, clamps, proximity_mm):
    if not values or len(values) != len(mesh['node_ids']):
        return {'status': 'UNAVAILABLE', 'reason': 'No matching surface stress field.'}
    index = max(range(len(values)), key=values.__getitem__)
    point = mesh['vertices'][3*index:3*index+3]
    result = {'status': 'LOCATED', 'node_id': mesh['node_ids'][index],
              'coordinates_mm': point, 'raw_peak_MPa': values[index],
              'basis': 'Raw surface nodal von Mises maximum; no nodes excluded.',
              'proximity_mm': proximity_mm}
    nearby = []
    for clamp in clamps:
        axis = clamp['normal_axis']
        radial = math.sqrt(sum((point[i]-clamp['center_mm'][i])**2 for i in range(3) if i != axis))
        plane_distance = abs(point[axis]-clamp['plane_coordinate_mm'])
        edge_distance = math.hypot(radial-clamp['radius_mm'], plane_distance)
        nearby.append({**clamp, 'radial_distance_mm': radial, 'edge_distance_mm': edge_distance,
                       'peak_in_coupled_set': result['node_id'] in clamp.get('node_ids', [])})
    if nearby:
        nearest = min(nearby, key=lambda item: item['edge_distance_mm'])
        nearest.pop('node_ids', None)
        result['nearest_rigid_clamp'] = nearest
        if nearest['edge_distance_mm'] <= proximity_mm:
            result['status'] = 'UNRESOLVED_CLAMP_EDGE_CONCENTRATION'
            result['warning'] = ('The raw stress maximum lies near an idealized rigid clamp edge. '
                                 'The abrupt rigid/free transition can create mesh-sensitive stress. '
                                 'Review the fixture model and local convergence before using this peak.')
    return result


def for_run(run, files, mesh, values):
    from core.project import run_project
    project = run_project(run)
    nodes, sets, rigid = {}, {}, {}
    for path, item in files:
        nodes.update(item['nodes']); sets.update(item['sets'])
        for line in path.read_text(encoding='utf-8').splitlines():
            if not re.match(r'^\s*\*RIGID BODY\b', line, re.I):
                continue
            fields = dict((k.strip().upper(), v.strip().upper()) for k, v in
                          (part.split('=', 1) for part in line.split(',')[1:] if '=' in part))
            if fields.get('REF NODE', '').isdigit():
                rigid[fields.get('NSET')] = int(fields['REF NODE'])
    clamps = []
    for interface in project.coupled:
        name = interface.set_name + '_COUPLED'
        radius = interface.clamp_radius_mm
        center = nodes.get(rigid.get(name))
        face = sets.get('NSET_' + str(interface.clamp_face).upper(), [])
        points = [nodes[n] for n in face if n in nodes]
        if not radius or center is None or len(points) < 3:
            continue
        ranges = [max(p[i] for p in points)-min(p[i] for p in points) for i in range(3)]
        axis = min(range(3), key=ranges.__getitem__)
        if ranges[axis] > 1e-4:
            continue  # Curved/oblique clamps need an explicit local coordinate frame.
        clamps.append({'interface': interface.id, 'set_name': name, 'center_mm': list(center),
                       'radius_mm': radius, 'normal_axis': axis,
                       'plane_coordinate_mm': points[0][axis], 'node_ids': sets.get(name, [])})
    # One local surface-edge length is a stated proximity heuristic, not acceptance.
    peak = max(range(len(values)), key=values.__getitem__)
    edges = []
    triangles = mesh['triangles']; xyz = mesh['vertices']
    for i in range(0, len(triangles), 3):
        triangle = triangles[i:i+3]
        if peak in triangle:
            for other in triangle:
                if other != peak:
                    edges.append(math.dist(xyz[3*peak:3*peak+3], xyz[3*other:3*other+3]))
    return diagnose(mesh, values, clamps, max(edges, default=0.0))
