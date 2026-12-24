from __future__ import annotations

import math
from pathlib import Path

from .common import folder, read, save_report, source, write
from .forming import report_springback_estimate, search_parameter_fixes, springback_estimate


def export_flat(flat, path):
    """Union the developed panels and bend strips, then subtract holes and reliefs."""
    import ezdxf
    from shapely.geometry import Point, Polygon, LineString
    from shapely.ops import unary_union
    from shapely import affinity
    doc = ezdxf.new('R2010')
    doc.units = 4  # mm
    for name, color in [('CUT', 7), ('BEND', 3), ('FORM', 5), ('NOTE', 2)]:
        doc.layers.new(name, dxfattribs={'color': color})
    model = doc.modelspace()
    areas = [Polygon(points) for points in flat['panels'].values()]
    areas += [Polygon(bend['strip']) for bend in flat['bends']]
    profile = unary_union(areas)
    cuts = [Polygon(item['outline']) for item in flat['reliefs']]
    for hole in flat['holes']:
        centre = hole['centre']
        cuts.append(LineString(hole['slot_ends']).buffer(hole['diameter_mm']/2, quad_segs=48)
                    if hole.get('slot_ends') else Point(centre).buffer(hole['diameter_mm']/2, quad_segs=48))
    if cuts:
        profile = profile.difference(unary_union(cuts))
    if not profile.is_valid or profile.is_empty:
        raise ValueError('The developed cut profile is invalid.')
    def outlines(geometry, offset=0):
        polygons = [geometry] if geometry.geom_type == 'Polygon' else list(geometry.geoms)
        for polygon in polygons:
            polygon = affinity.translate(polygon, xoff=offset)
            for ring in [polygon.exterior, *polygon.interiors]:
                model.add_lwpolyline(list(ring.coords)[:-1], close=True, dxfattribs={'layer': 'CUT'})
    outlines(profile)
    for bend in flat['bends']:
        model.add_line(*bend['line'], dxfattribs={'layer': 'BEND'})
        model.add_text(f"{bend['tag']} {bend['direction']} {bend['angle_deg']:g} deg",
                       dxfattribs={'height': 1.5, 'layer': 'NOTE', 'insert': bend['line'][0]})
    offset = flat['blank_mm'][0] + 20
    for name, plate in flat.get('plates', {}).items():
        outlines(Polygon(plate['outline']), offset)
        model.add_text(name, dxfattribs={'height': 2, 'layer': 'NOTE', 'insert': (offset, -5)})
        offset += plate['blank_mm'][0] + 20
    for item in flat.get('pressed', []):
        model.add_circle(item['centre'], item['width_mm']/2, dxfattribs={'layer': 'FORM'})
    for item in flat.get('bend_ribs', []):
        for outline in item['outlines'].values():
            model.add_lwpolyline(outline, close=True, dxfattribs={'layer': 'FORM'})
    model.add_text('DRAFT - confirm K-factor, springback and forming draw-in before cutting',
                   dxfattribs={'height': 2, 'layer': 'NOTE', 'insert': (0, -10)})
    doc.saveas(path)
    return {'area_mm2': profile.area, 'cut_profile_components': 1 if profile.geom_type == 'Polygon' else len(profile.geoms)}


def generate(run, settings):
    from core.sheet import K_RANGE, SheetPart, flat_report
    from modules.m4_concepts.templates import generate_concept
    project, original = source(run)
    target = folder(run, 'M11')
    target.mkdir(parents=True, exist_ok=True)
    values = {**original.parameters.model_dump(), **settings.approved_parameter_changes}
    params = project.concept(values)
    artifact, dfm = generate_concept(params, target / 'cad', project=project)
    files = list((target / 'cad').glob('*'))
    feature_data = read(target / 'cad' / f'{params.concept_id}_features.json')
    feature_data['rules']=per_feature_rule_rows(params,feature_data.get('features'),project)
    open_items = list(dfm.violations) + list(dfm.unevaluated_checks)
    search = {'status':'DISABLED','proposals':[],'trials':[],'evaluations':0}
    if getattr(settings.shop,'fix_search_enabled',True) and dfm.violations:
        search = cad_parameter_fixes(project, params, dfm, feature_data, target/'fix_search',
                                     budget=getattr(settings.shop,'fix_search_budget',24))
        write(target/'parameter_fix_search.json',search)
        files.append(target/'parameter_fix_search.json')
        files.extend(run/name for proposal in search['proposals'] for name in proposal.get('cad_artifacts',[]))
    proposals = [{'finding': '; '.join(dfm.violations),
                  'proposal': 'Regenerated CAD clears every measured DfM check without introducing a new failed or unmeasured check.',
                  'parameter_changes': proposal['changes'], 'measurements':proposal.get('measurements'),
                  'cad_artifacts':proposal.get('cad_artifacts',[]),
                  'status':'AWAITING_ENGINEER_APPROVAL',
                  'normalised_change':proposal['normalised_change']}
                 for proposal in search['proposals']]
    if dfm.violations and not proposals:
        proposals = [{'finding':text,'proposal':'No verified bounded parameter correction was found; review the feature, rule or design topology.',
                      'status':'ENGINEER_ACTION_REQUIRED'} for text in dfm.violations]
    shop = settings.shop
    flat = None
    flat_range = []
    sheet = project.family.sheets.get(params.template_name)
    if sheet is None:
        open_items.append('This solid template has no validated sheet feature tree. A production flat pattern cannot be derived from its projection.')
    else:
        result = flat_report(sheet, params, shop.k_factor)
        write(target / 'flat_pattern.json', result)
        files.append(target / 'flat_pattern.json')
        if shop.k_factor is None:
            for label,k_factor in [('low',K_RANGE[0]),('high',K_RANGE[1])]:
                developed=SheetPart(sheet,params).flat(k_factor)
                name=f'flat_pattern_k_{label}.dxf'
                developed['cut_profile']=export_flat(developed,target/name)
                flat_range.append({'label':label,'k_factor':k_factor,'blank_mm':developed['blank_mm'],
                                   'file':(target/name).relative_to(run).as_posix(),'flat':developed,
                                   'status':'DRAFT_RANGE_ONLY'})
                files.append(target/name)
            open_items.append('Low/high K-factor draft DXFs show the developed range; supply a shop-calibrated K-factor before production cutting.')
        else:
            flat = result['flat']
            flat['cut_profile'] = export_flat(flat, target / 'flat_pattern.dxf')
            files.append(target / 'flat_pattern.dxf')
    stock = []
    if (flat or flat_range) and shop.stock_sheet_mm:
        for basis in ([{'label':'calibrated','flat':flat}] if flat else flat_range):
            developed=basis['flat']
            blanks = {'main': developed['blank_mm'], **{k: p['blank_mm'] for k, p in developed.get('plates', {}).items()}}
            for name, (a,b) in blanks.items():
                x,y = shop.stock_sheet_mm
                fits = (a <= x and b <= y) or (b <= x and a <= y)
                stock.append({'blank': name, 'basis':basis['label'],'size_mm': [a,b], 'stock_mm': [x,y], 'status': 'PASS' if fits else 'FAIL'})
                if not fits:
                    open_items.append(name + ': blank exceeds stocked sheet at '+basis['label']+' K-factor.')
    if not shop.stock_sheet_mm:
        open_items.append('Stocked sheet dimensions are missing.')
    if not shop.reference:
        open_items.append('Shop capability and K-factor source reference is missing.')
    method=getattr(shop,'springback_method','report_gardiner')
    if method=='measured' and shop.springback_deg is None:
        open_items.append('Measured springback allowance is missing.')
    if method!='measured' and not getattr(shop,'springback_reference',''):
        open_items.append('Calculated springback is a provisional strip estimate; a reviewed model/material and shop bend-trial reference is required.')
    if not shop.formability_reference:
        open_items.append('Formability, reliefs and any rib/emboss draw-in require a reviewed process reference.')
    if sheet and (sheet.pressed or sheet.bend_ribs):
        open_items.append('Pressed features need a validated draw-in/blank correction before production cutting.')
    if sheet and sheet.welds and not shop.process_deviation_reference:
        open_items.append('The design joins separate sheet plates by welding. Approve a sourced manufacturing-process deviation before relying on this route.')
    bends = []
    bend_geometry=(flat or (flat_range[0]['flat'] if flat_range else None))
    if bend_geometry:
        for bend in bend_geometry['bends']:
            entry={k:v for k,v in bend.items() if k not in {'strip','line'}}
            if method=='measured':
                entry.update({'springback_method':'measured','overbend_deg':shop.springback_deg,
                              'proposed_tool_rotation_deg':bend['angle_deg']+shop.springback_deg if shop.springback_deg is not None else None})
            else:
                calculate=report_springback_estimate if method=='report_gardiner' else springback_estimate
                estimate=calculate(thickness_mm=params.thickness_mm,inside_radius_mm=bend['inside_radius_mm'],
                    bend_angle_deg=bend['angle_deg'],elastic_modulus_mpa=float(project.material['E_MPa']),
                    yield_stress_mpa=float(project.material['min_yield_MPa']))
                entry.update({'springback_method':method,'overbend_deg':estimate['overbend_deg'],
                              'proposed_tool_rotation_deg':estimate['proposed_tool_rotation_deg'],
                              'calculation':estimate,'review_reference':getattr(shop,'springback_reference','')})
            bends.append(entry)
    if settings.approved_parameter_changes:
        open_items.append('Corrected CAD differs from the source run. Rebuild M4–M9 on a linked run before design release.')
    instruction = ['M11 sheet-metal review', f'Run: {run.name}', f'Concept: {params.concept_id}',
                   'Status: DRAFT', '', *['OPEN: '+x for x in open_items], '',
                   'Springback is a supplied bend-trial allowance or an explicitly provisional elastic-plastic strip calculation, not a forming simulation.',
                   'DXF CUT contours use polygonal circle/slot approximation; review CAM tolerances and kerf.']
    (target / 'dfm_report.txt').write_text('\n'.join(instruction), encoding='utf-8')
    files.append(target / 'dfm_report.txt')
    return save_report(run, 'M11', settings, {'status': 'REVIEW_REQUIRED', 'review_ready': not open_items,
        'concept_id': params.concept_id, 'dfm': dfm.model_dump(), 'rules': feature_data['rules'],
        'rule_summary':{status:sum(row['status']==status for row in feature_data['rules']) for status in ('PASS','FAIL','NOT_EVALUATED')},
        'tightest_rules':sorted([row for row in feature_data['rules'] if row.get('margin_mm') is not None],key=lambda row:row['margin_mm'])[:5],
        'proposed_fixes': proposals, 'parameter_fix_search':search,'flat': flat,'flat_range':flat_range,
        'stock_checks': stock, 'bend_allowances': bends,
        'open_items': open_items, 'corrected_parameters': params.model_dump()}, files)


def cad_parameter_fixes(project,params,baseline_dfm,baseline_features,target,budget=24):
    """Regenerate bounded editable CAD changes and retain only verified DfM fixes."""
    from modules.m4_concepts.templates import generate_concept
    target.mkdir(parents=True,exist_ok=True)
    parameters=params.model_dump()
    rules=baseline_features.get('rules',[])
    failed={item['rule'] for item in rules if item['status']=='FAIL'}
    preferred=[]
    priorities={
        'hole_to_bend':['bolt_from_web_mm','bolt_from_bend_mm','bolt_from_upright_mm','bolt_hole_dia_mm'],
        'bend_radius':['inside_bend_radius_mm'],
        'hole_to_edge':['base_width_mm','base_length_mm','locator_offset_mm','top_flange_length_mm'],
        'tool_access':['base_width_mm','side_flange_height_mm'],
        'flange_flat':['base_length_mm','top_flange_length_mm','height_mm'],
        'weld_nut_to_edge':['base_width_mm','top_flange_length_mm','bolt_from_web_mm'],
    }
    for rule in sorted(failed):preferred.extend(priorities.get(rule,[]))
    editable=list(project.family.template(params.template_name).editable)
    ordered=list(dict.fromkeys([*preferred,*[name for name in editable if name!='thickness_mm'],'thickness_mm']))
    bounds={}
    for name in ordered:
        if name not in editable or not isinstance(parameters.get(name),(int,float)):continue
        declaration=project.family.spec.parameters[name]
        narrowed=project.spec.parameters.get(name)
        control=(narrowed.control if narrowed and narrowed.control else None) or declaration.control
        lower=[declaration.min,control.min if control else None,narrowed.min if narrowed else None]
        lower.extend(limit.above+1e-6 for limit in (declaration,narrowed) if limit and limit.above is not None)
        upper=[declaration.max,control.max if control else None,narrowed.max if narrowed else None]
        lower=[value for value in lower if value is not None]
        upper=[value for value in upper if value is not None]
        low=max(lower) if lower else max(0.001,parameters[name]*0.25)
        high=min(upper) if upper else parameters[name]*2
        step=control.step if control else max(0.05,parameters[name]*0.025)
        if low<high and low<=parameters[name]<=high:bounds[name]=(float(low),float(high),float(step))
    counter=0
    def signature(dfm,data):
        rule_messages={r.get('message') for r in data.get('rules',[]) if r.get('message')}
        return {'failures':sorted({'rule:'+r['rule']+'@'+str(r.get('feature') or '') for r in data.get('rules',[]) if r['status']=='FAIL'} |
                                 {'requirement:'+text.split(':',1)[0] for text in dfm.violations if text not in rule_messages}),
                'unknown':sorted({'rule:'+r['rule']+'@'+str(r.get('feature') or '') for r in data.get('rules',[]) if r['status']=='NOT_EVALUATED'} |
                                 {'measurement:'+text for text in dfm.unevaluated_checks}),
                'passed':dfm.passed,'measurements':data.get('rules',[])}
    baseline=signature(baseline_dfm,baseline_features)
    def evaluate(values):
        nonlocal counter
        if all(math.isclose(values[name],parameters[name],abs_tol=1e-10) for name in bounds):return baseline
        counter+=1
        changed=project.concept({**parameters,**values})
        output=target/f'trial-{counter:03d}'
        _,dfm=generate_concept(changed,output,project=project)
        data=read(output/f'{params.concept_id}_features.json')
        data['rules']=per_feature_rule_rows(changed,data.get('features'),project)
        result=signature(dfm,data)
        result['cad_artifacts']=[file.relative_to(target.parent.parent).as_posix() for file in sorted(output.glob('*')) if file.is_file()]
        return result
    result=search_parameter_fixes({name:float(parameters[name]) for name in bounds},bounds,evaluate,budget=budget)
    result.update({'parameter_bounds':{name:{'low':low,'high':high,'step':step} for name,(low,high,step) in bounds.items()},
                   'method':'Bounded editable-parameter search with actual CAD regeneration and all configured DfM checks.'})
    return result


def per_feature_rule_rows(params,features,project):
    """Keep every feature's measurement/margin, following upstream's M11 report.

    Adapted from upstream's m10-m13 branch, commit 4aa683a,
    modules/m11_dfm/check.py:rule_rows. M4's aggregate result remains unchanged.
    """
    from core.features import Feature,run_rule
    used=project.spec.dfm.rules
    if features is None:
        return [{'rule':name,'label':rule.label,'requirement':used[name].requirement,'feature':None,
                 'status':'NOT_EVALUATED','reason':'The CAD generator wrote no feature measurements.'}
                for name,rule in project.family.rules.items() if name in used]
    measured=[Feature.model_validate(item) if isinstance(item,dict) else item for item in features]
    nuts=project.spec.dfm.weld_nuts
    measured=[item.model_copy(update={'measures':{**item.measures,'nut_to_edge_mm':
        item.measures['edge_mm']+item.size_mm/2-nuts[item.tag].corner_radius_mm}})
        if item.tag in nuts and 'edge_mm' in item.measures else item for item in measured]
    rows=[]
    for name,rule in project.family.rules.items():
        if name not in used:continue
        for feature in (item for item in measured if item.kind in rule.kinds):
            result=run_rule(name,rule,used[name],project.rule_source(name),[feature],params.thickness_mm,params.inside_bend_radius_mm)
            if result.status=='NOT_APPLICABLE':continue
            margin=None
            if result.value_mm is not None and result.limit_mm is not None:
                margin=result.value_mm-result.limit_mm if rule.bound=='at_least' else result.limit_mm-result.value_mm
            rows.append({**result.model_dump(),'feature':feature.tag,'kind':feature.kind,'bound':rule.bound,
                         'margin_mm':round(margin,4) if margin is not None else None})
    return rows
