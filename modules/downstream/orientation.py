"""Nominal locating-pattern mistake-proofing screens, not a whole-vehicle fit proof."""
from __future__ import annotations

import numpy as np
from itertools import permutations


def pattern_fits(features, pins, matrix, anchor, pin_diameter, slot_lengths=None, slot_axes=None):
    slots=slot_lengths or {};axes=slot_axes or {}
    transform=np.asarray(matrix,dtype=float);origin=np.asarray(anchor,dtype=float)
    choices=[];uncertain=False;margins=[]
    for pin in pins:
        point=np.asarray(pin,dtype=float);matches=[];row=[]
        for index,f in enumerate(features):
            centre=transform@(np.asarray(f['position_mm'])-origin)+origin
            normal=transform@np.asarray(f['axis'],dtype=float)
            if np.linalg.norm(normal)<1e-12:raise ValueError('Locating-feature axis is zero.')
            normal/=np.linalg.norm(normal)
            error=point-centre;error-=np.dot(error,normal)*normal
            clearance=(f['size_mm']-pin_diameter)/2
            distance=np.linalg.norm(error)
            if f['kind']=='slot':
                length=slots.get(f['tag']);axis=axes.get(f['tag'])
                if length is not None and axis is not None:
                    if length<f['size_mm']:raise ValueError('Slot overall length must be at least its width.')
                    along=transform@np.asarray(axis,dtype=float)
                    if np.linalg.norm(along)<1e-12:raise ValueError('Slot axis is zero.')
                    along/=np.linalg.norm(along)
                    if abs(np.dot(along,normal))>1e-6:raise ValueError('Slot axis must lie in its mounting plane.')
                    coordinate=np.dot(error,along)
                    across=error-coordinate*along
                    distance=np.hypot(np.linalg.norm(across),max(0,abs(coordinate)-(length-f['size_mm'])/2))
                elif distance>clearance+1e-7:
                    uncertain=True
            if clearance>=0 and distance<=clearance+1e-7:matches.append(index)
            row.append(float(clearance-distance))
        choices.append(matches)
        margins.append(row)
    def assign(i,used):
        if i==len(choices):return []
        for index in choices[i]:
            if index not in used:
                rest=assign(i+1,used|{index})
                if rest is not None:return [index,*rest]
        return None
    assignment=assign(0,set())
    best_margin=max((min(margins[i][j] for i,j in enumerate(candidate))
                     for candidate in permutations(range(len(features)),len(pins))),default=None) if pins else None
    return {'fits':assignment is not None,'assignment':assignment,'incomplete_slot_geometry':uncertain,
            'best_assignment_margin_mm':best_margin,
            'margin_basis':'Smallest radial pin clearance under the best one-to-one assignment; negative indicates interference. Missing slot dimensions make margin provisional.'}


def orientation_checks(features, datum_tags, anchor, config):
    locating=[features[tag] for tag in datum_tags if tag in features and features[tag]['kind'] in {'locating_hole','slot'}]
    if not config.orientation_checks:
        return {'status':'NOT_EVALUATED','checks':[],'reason':'Automatic orientation checks are disabled.'}
    if len(locating)<2:
        return {'status':'NOT_EVALUATED','checks':[],'reason':'At least two modeled locating features are required.'}
    diameter=config.locating_pin_diameter_mm or min(f['size_mm'] for f in locating)
    pins=[f['position_mm'] for f in locating]
    transforms={'rotated_180':np.diag([-1,-1,1]),'mirror_left_right':np.diag([1,-1,1])}
    checks=[]
    for name,matrix in transforms.items():
        result=pattern_fits(locating,pins,matrix,anchor,diameter,config.slot_lengths_mm,config.slot_axes)
        if result['fits']:
            permitted=name.startswith('mirror') and config.same_part_left_right and bool(config.interchangeability_reference)
            state='ACCEPTED_INTERCHANGEABLE' if permitted else 'FAIL'
        else:state='NOT_EVALUATED' if result['incomplete_slot_geometry'] or not config.locating_pin_reference else 'PASS'
        checks.append({'orientation':name,'status':state,'can_fit_nominal_pins':result['fits'],
                       'best_assignment_margin_mm':result['best_assignment_margin_mm'],
                       'feature_assignment':[locating[i]['tag'] for i in result['assignment']] if result['assignment'] is not None else None,
                       'incomplete_slot_geometry':result['incomplete_slot_geometry']})
    state='FAIL' if any(c['status']=='FAIL' for c in checks) else 'PASS' if all(c['status'] in {'PASS','ACCEPTED_INTERCHANGEABLE'} for c in checks) else 'NOT_EVALUATED'
    return {'status':state,'checks':checks,'pin_diameter_mm':diameter,'reference':config.locating_pin_reference or 'Nominal CAD locator pattern; diameter inferred from minimum aperture (screening assumption).',
            'anchor_mm':list(anchor),'note':'Rigid pattern tests about the floor-bolt anchor in the saved CAD frame: 180 degrees about Z and reflection across its XZ plane. Hole/slot assignment may swap. Full body/mating-part collision and production pin tolerances require separate review.'}
