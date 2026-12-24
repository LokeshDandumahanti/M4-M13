from __future__ import annotations

from pathlib import Path

from .common import folder, read, save_report, source


def generate(run, settings):
    import numpy as np
    from build123d import Align, Cylinder, Plane, import_step
    from modules.m4_concepts.templates import generate_concept
    project, original = source(run)
    target = folder(run, 'M12')
    target.mkdir(parents=True, exist_ok=True)
    files, dependencies, open_items = [], [], []
    artifact = original
    if settings.approved_parameter_changes:
        params = project.concept({**original.parameters.model_dump(), **settings.approved_parameter_changes})
        artifact,_ = generate_concept(params,target/'cad',project=project)
        files += list((target/'cad').glob('*'))
        open_items.append('Corrected CAD requires a linked CAE rerun before release.')
    solid = import_step(artifact.step_path)
    features_file = Path(artifact.step_path).with_name(artifact.parameters.concept_id+'_features.json')
    features = {f['tag']:f for f in read(features_file,{}).get('features',[])}
    mates = []
    for item in settings.assembly.mating_parts:
        path = (run/item.file).resolve()
        if not path.is_relative_to(run.resolve()) or path.suffix.lower() not in {'.step','.stp'} or not path.is_file():
            raise ValueError('Mating STEP must exist inside this run, in the same assembly coordinate system.')
        dependencies.append(path)
        mates.append((item.file,import_step(path)))
    checks, register = [], []
    for interface in project.interfaces('fixed','loaded'):
        feature = features.get(interface.region_tag)
        fastener = settings.assembly.fasteners.get(interface.region_tag)
        register.append({**interface.model_dump(),'feature':feature,
                         'fastener':fastener.model_dump() if fastener else None})
        if not feature or not fastener:
            checks.append({'interface':interface.id,'status':'NOT_EVALUATED','reason':'Feature or sourced fastener/tool dimensions are missing.'})
            open_items.append(interface.id+': fastener catalogue, socket radius/reach and torque are required.')
            continue
        radial = feature.get('measures',{}).get('tool_mm')
        radial_status = 'NOT_EVALUATED' if radial is None else 'PASS' if radial>=fastener.tool_radius_mm else 'FAIL'
        check = {'interface':interface.id,'radial_status':radial_status,'available_radius_mm':radial,
                 'required_radius_mm':fastener.tool_radius_mm,'source':fastener.reference,'collisions':[]}
        axis = np.asarray(feature['axis'],dtype=float)*fastener.approach
        axis /= np.linalg.norm(axis)
        start = np.asarray(feature['position_mm']) + axis*(artifact.parameters.thickness_mm/2+0.02)
        envelope = Plane(origin=tuple(start),z_dir=tuple(axis))*Cylinder(fastener.tool_radius_mm,fastener.tool_reach_mm,
                                align=(Align.CENTER,Align.CENTER,Align.MIN))
        for name,part in [('bracket',solid),*mates]:
            intersection = part.intersect(envelope)
            volume = sum(abs(piece.volume) for piece in intersection.solids()) if intersection else 0
            if volume>1e-3:
                check['collisions'].append({'part':name,'intersection_mm3':volume})
        check['axial_status'] = 'FAIL' if check['collisions'] else 'PASS' if mates else 'NOT_EVALUATED'
        check['status'] = 'FAIL' if 'FAIL' in {radial_status,check['axial_status']} else 'PASS' if radial_status==check['axial_status']=='PASS' else 'NOT_EVALUATED'
        checks.append(check)
        if check['status']!='PASS': open_items.append(interface.id+': tool access '+check['status']+'.')
        if fastener.torque_Nm is None: open_items.append(interface.id+': tightening torque is missing.')
        if interface.joint=='weld_nut' and not fastener.weld_reference:
            open_items.append(interface.id+': weld-nut attachment and destructive-test reference is missing.')
    if not mates: open_items.append('Supply aligned mating STEP geometry for installed tool clearance.')
    if not settings.assembly.reference: open_items.append('Assembly-line constraints and interface approval reference are missing.')
    if not settings.assembly.mistake_proofing_reference:
        open_items.append('Reversed fit and left/right interchange require an installed-assembly mistake-proofing review.')
    from .orientation import orientation_checks
    fixed=project.interfaces('fixed')
    anchor_feature=next((features[i.region_tag] for i in fixed if i.region_tag in features),None)
    orientation=orientation_checks(features,[i.region_tag for i in project.interfaces('datum')],
                                   anchor_feature['position_mm'] if anchor_feature else (0,0,0),settings.assembly)
    if orientation['status']!='PASS':
        open_items.append('Automatic locating-pattern orientation check: '+orientation['status']+'. Wrong-handed/reversed fit or missing pin geometry needs resolution.')
    sequence = [
        'Verify drawing revision, material lot, hole pattern, coating and part orientation.',
        'Locate and projection-weld the nuts using the reviewed weld schedule; inspect location and attachment.',
        'Place the bracket against the approved floor datums and engage the locator/slot.',
        'Insert the fixed-interface and loaded-interface fasteners loosely; verify fit without forcing.',
        'Tighten in the approved order to the sourced torque values; record tool and torque trace.',
        'Inspect seating, orientation, clearances and coating damage; record the assembly review.'
    ]
    lines = [f'M12 assembly instructions - DRAFT - {run.name}', '', *[f'{i+1}. {s}' for i,s in enumerate(sequence)],
             '', 'Fastener register:', *[str(item) for item in register], '', 'Orientation checks:',str(orientation), '', *['OPEN: '+s for s in open_items]]
    instructions = target/'assembly_instructions.txt'
    instructions.write_text('\n'.join(lines),encoding='utf-8')
    files.append(instructions)
    feature_rules = read(features_file,{}).get('rules',[])
    weld_checks = [r for r in feature_rules if 'weld' in r['rule']]
    for check in weld_checks:
        if check['status'] not in {'PASS','NOT_APPLICABLE'}:
            open_items.append('Weld geometry: '+check['rule']+' '+check['status'])
    return save_report(run,'M12',settings,{'status':'REVIEW_REQUIRED','review_ready':not open_items,
        'interfaces':register,'tool_access':checks,'weld_checks':weld_checks,'sequence':sequence,
        'orientation':orientation,
        'proposed_fixes':[{'finding':s,'proposal':'Review interface position, access direction, fastener/tool choice or joint specification; apply dimension changes only with an engineer reference.'} for s in open_items],
        'open_items':open_items},files,dependencies)
