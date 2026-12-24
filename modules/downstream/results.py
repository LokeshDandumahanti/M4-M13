from __future__ import annotations

import csv
from html import escape
from pathlib import Path

from modules.m7_dvp.evidence import read_plan, solve_and_record
from modules.m9_results.assess import assess_run
from .common import folder, read, save_report


def generate(run, settings, solve=False):
    plan, _ = read_plan(run)
    if solve:
        for activity in plan['cae_load_cases']:
            print('Solving ' + activity['dvp_id'], flush=True)
            solve_and_record(run, activity['dvp_id'], allow_exploratory=True, timeout_s=3600, fast=True)
    assessment = assess_run(run)
    target = folder(run, 'M9')
    target.mkdir(parents=True, exist_ok=True)
    cases = [case.model_dump(mode='json') for case in assessment.cases]
    by_id = {case['dvp_id']: case for case in cases}
    rows = []
    for req, activities in plan.get('rtm_links', {}).items():
        linked = [by_id.get(activity) for activity in activities]
        relevant = [case for case in linked if case]
        failure = any(case['model_currency'] == 'CURRENT' and case['acceptance_outcome'] == 'FAIL' for case in relevant)
        closed = bool(linked) and all(case and case['model_currency'] == 'CURRENT' and
                    case['acceptance_outcome'] == 'PASS' and not case['screening_only'] and
                    case['engineering_validity'] == 'RELEASE_VALIDATED' for case in linked)
        rows.append({'requirement': req, 'activities': ', '.join(activities),
                     'status': 'FAIL' if failure else 'CAE_PASS_REVIEW_REQUIRED' if closed else 'OPEN',
                     'note': 'CAE evidence does not replace physical, system or engineer verification.'})
    with (target / 'rtm_m9.csv').open('w', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=['requirement', 'activities', 'status', 'note'])
        writer.writeheader()
        writer.writerows(rows)
    hotspots = []
    raw_inputs = []
    # Only locate hotspots when the actual solver output and its element connectivity exist.
    for case in cases:
        record = read(run / 'verification_evidence' / (str(case.get('evidence_id')) + '.json'), {})
        candidates = [(run / str(p)).resolve() for p in record.get('output_files', [])
                      if str(p).endswith('.dat') and (run / str(p)).is_file()
                      and (run / str(p)).resolve().is_relative_to(run.resolve())]
        if not candidates:
            hotspots.append({'activity': case['dvp_id'], 'status': 'NOT_AVAILABLE',
                             'reason': 'Raw element stress output is not included in this saved run.'})
        else:
            raw_inputs.append(candidates[0])
            hotspot=stress_hotspot(candidates[0], case['dvp_id'])
            if hotspot.get('peak'):
                hotspot.update(locate_element(run,hotspot['peak']['element']))
            hotspots.append(hotspot)
    table = ''.join('<tr>' + ''.join('<td>' + escape(str(case[key])) + '</td>' for key in
                    ('dvp_id', 'solver_status', 'model_currency', 'acceptance_outcome', 'engineering_validity')) + '</tr>'
                    for case in cases)
    (target / 'cae_report.html').write_text('<!doctype html><meta charset="utf-8"><title>M9 CAE report</title>'
        '<style>body{font:15px system-ui;margin:40px}td,th{padding:10px;border:1px solid #ccc}table{border-collapse:collapse}</style>'
        '<h1>M9 CAE assessment — ' + escape(run.name) + '</h1><p>Numerical acceptance and engineering validity are separate. '
        'Screening and missing evidence cannot close a requirement.</p><table><tr><th>Case</th><th>Solver</th><th>Currency</th>'
        '<th>Acceptance</th><th>Validity</th></tr>' + table + '</table><h2>Hotspots</h2><pre>' +
        escape('\n'.join(str(item) for item in hotspots)) + '</pre>', encoding='utf-8')
    open_items = [case['dvp_id'] + ': ' + case['acceptance_outcome'] + ', ' + case['engineering_validity']
                  for case in cases if case['acceptance_outcome'] != 'PASS' or case['model_currency'] != 'CURRENT'
                  or case['screening_only'] or case['engineering_validity'] != 'RELEASE_VALIDATED']
    complete = bool(cases) and all(c['solver_status']=='COMPLETED' and c['model_currency']=='CURRENT' for c in cases)
    return save_report(run, 'M9', settings, {'status': 'REVIEW_REQUIRED', 'review_ready': complete,
        'release_ready': not open_items and bool(cases),
        'review_scope': 'Approval records review of the assessment, including failed or screening cases. It does not approve the design or close physical/system verification.',
        'open_items': open_items, 'cases': cases, 'summary': assessment.summary, 'rtm': rows, 'hotspots': hotspots},
        [target / 'cae_report.html', target / 'rtm_m9.csv', run / 'm9_results/m9_report.json'],raw_inputs)


def stress_hotspot(path: Path, activity):
    import math
    import re
    peak = None
    active = False
    for line in path.read_text(encoding='utf-8', errors='ignore').splitlines():
        if 'stresses (' in line.lower() and 'for set' in line.lower():
            active = True
            continue
        if active and line.strip():
            cols = line.split()
            if len(cols) < 8 or not re.fullmatch(r'\d+', cols[0]) or not re.fullmatch(r'\d+', cols[1]):
                active = False
                continue
            try:
                x, y, z, xy, xz, yz = [float(c.replace('D', 'E')) for c in cols[2:8]]
                vm = math.sqrt(((x-y)**2 + (y-z)**2 + (z-x)**2)/2 + 3*(xy*xy+xz*xz+yz*yz))
                if math.isfinite(vm) and (peak is None or vm > peak['von_mises_MPa']):
                    peak = {'element': int(cols[0]), 'integration_point': int(cols[1]), 'von_mises_MPa': vm}
            except ValueError:
                continue
    return {'activity': activity, 'status': 'LOCATED' if peak else 'NOT_AVAILABLE', 'peak': peak,
            'interpretation': 'Inspect the element near clamps, holes and bends. Peak stress alone does not establish a cause.'}


def locate_element(run,element_id):
    """Locate a reported integration-point hotspot from the matching mesh connectivity."""
    from .common import source
    import math
    for mesh in (run/'m8_cae').glob('*_mesh.inp'):
        section='';nodes=None
        with mesh.open(encoding='utf-8',errors='ignore') as stream:
            for line in stream:
                if line.startswith('*'):
                    section=line.upper().split(',')[0].strip()
                    continue
                if section=='*ELEMENT':
                    fields=[p.strip() for p in line.split(',') if p.strip()]
                    if fields and fields[0]==str(element_id):
                        nodes=set(map(int,fields[1:]));break
        if not nodes:continue
        positions=[];section=''
        with mesh.open(encoding='utf-8',errors='ignore') as stream:
            for line in stream:
                if line.startswith('*'):
                    section=line.upper().split(',')[0].strip();continue
                if section=='*NODE':
                    fields=[p.strip() for p in line.split(',') if p.strip()]
                    if fields and int(fields[0]) in nodes:
                        positions.append(tuple(map(float,fields[1:4])))
        if len(positions)!=len(nodes):return {'location_status':'MESH_NODE_DATA_INCOMPLETE'}
        point=tuple(sum(p[i] for p in positions)/len(positions) for i in range(3))
        _,artifact=source(run)
        nearest=min(artifact.tagged_regions,key=lambda r:math.dist(point,r.centroid_mm),default=None)
        return {'centroid_mm':point,'mesh':mesh.relative_to(run).as_posix(),
                'nearest_tag':nearest.tag if nearest else None,
                'hypothesis':'Possible hole/bend concentration or idealised clamp effect. Check the local geometry, load path and mesh refinement; this nearest-tag association is not a failure diagnosis.'}
    return {'location_status':'MATCHING_ELEMENT_NOT_FOUND'}
