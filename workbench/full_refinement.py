"""Retained, exploratory full CalculiX solves on linked meshes of one CAD part."""
from __future__ import annotations
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import threading
import time
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parents[1]
METRICS=('max_displacement_mm','von_mises_p99_MPa','max_von_mises_MPa')

def meshing_method(conforming_clamps=False):
    return 'cad_imprinted_clamp_radii' if conforming_clamps else 'legacy_node_radius_cutoff'

def check_meshing_method(report, conforming_clamps):
    expected=meshing_method(conforming_clamps)
    if report.get('meshing_method','legacy_node_radius_cutoff')!=expected:
        raise ValueError('Cannot mix clamp meshing methods in one refinement study; use a separate source run.')

def read(path,default=None):
    try:return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError,ValueError):return default

def write(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,indent=2,allow_nan=False),encoding='utf-8');temp.replace(path)

def stamp():return datetime.now(timezone.utc).isoformat()

def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def status(run):
    run=Path(run)
    parent=read(run/'full_refinement_parent.json',{}).get('source_run')
    if parent and Path(parent).name==parent:run=ROOT/'runs'/parent
    return read(run/'full_refinement/report.json',{'status':'NOT_RUN','source_run':run.name,'levels':[],'comparisons':[]})

def active_jobs():
    import psutil
    found=[]
    for path in (ROOT/'runs').glob('*/full_refinement/report.json'):
        report=read(path,{})
        if report.get('status')!='RUNNING':continue
        try:
            process=psutil.Process(report['pid'])
            if 'workbench.full_refinement' in process.cmdline():found.append({'run':path.parents[1].name,'status':'RUNNING'})
        except (psutil.Error,KeyError):pass
    return found

def comparisons(levels,tolerance=.05):
    rows=[]
    for a,b in zip(levels,levels[1:]):
        refined=b['node_count']>a['node_count'] and b['element_count']>a['element_count'] and b['mesh_sha256']!=a['mesh_sha256']
        changes={k:abs(b['metrics'][k]-a['metrics'][k])/max(abs(b['metrics'][k]),1e-12) for k in METRICS}
        rows.append({'from_level':a['index'],'to_level':b['index'],'effective_refinement':refined,'relative_changes':changes,
                     'within_tolerance':refined and all(v<=tolerance for v in changes.values()),
                     'reason':'Distinct finer mesh.' if refined else 'Mesh refinement was not established.'})
    return rows

def prepare(source, target, size, case_id, conforming_clamps=False):
    from modules.downstream.common import source as source_artifact
    from modules.m8_cae_prep.mesher import mesh_step_for_calculix
    from modules.m8_cae_prep.deck_builder import build_calculix_deck,check_sop_compliance
    from modules.m8_cae_prep.preflight import run_m8_preflight
    from modules.m8_cae_prep.deck_manifest import write_deck_manifest
    from schemas.pipeline import DvpLoadCase
    project,artifact=source_artifact(source)
    cid=artifact.parameters.concept_id
    if target.exists():raise ValueError('Refusing to overwrite a linked run.')
    target.mkdir(parents=True)
    for name in ('run_manifest.json','workbench_request.json'):
        if (source/name).exists():shutil.copyfile(source/name,target/name)
    for folder in ('m4_concepts','m5_screening','m6_dfmea'):
        (target/folder).mkdir()
        for path in (source/folder).glob('*'):
            if path.is_file() and (path.suffix in ('.json','.step','.png')):shutil.copyfile(path,target/folder/path.name)
    plan=read(source/'m7_dvp/dvp_package.json')
    case=next(x for x in plan['cae_load_cases'] if x['load_case_id']==case_id)
    plan['cae_load_cases']=[case]
    write(target/'m7_dvp/dvp_package.json',plan)
    write(target/'full_refinement_parent.json',{'source_run':source.name,'case_id':case_id,'mesh_size_mm':size,
          'meshing_method':meshing_method(conforming_clamps)})
    artifact.step_path=str(target/'m4_concepts'/f'{cid}.step')
    local_project=copy.deepcopy(project)
    local_project.sop=copy.deepcopy(project.sop)
    local_project.sop['mesh']['global_size_mm']['detailed_m8']=size
    # Coarse starting levels intentionally do not enforce the production size
    # cap. Original SOP deviations are calculated and retained below.
    m8=target/'m8_cae'
    mesh,sets,quality=mesh_step_for_calculix(cid,Path(artifact.step_path),artifact.tagged_regions,m8,
        sheet_thickness_mm=None,inside_bend_radius_mm=artifact.parameters.inside_bend_radius_mm,project=local_project,
        conforming_clamps=conforming_clamps)
    local_evidence={**quality.local_refinement_evidence,'estimated_elements_through_thickness':artifact.parameters.thickness_mm/size}
    quality=quality.model_copy(update={'local_refinement_evidence':local_evidence})
    compliant,deviations=check_sop_compliance(quality,project=project)
    quality=quality.model_copy(update={'sop_compliant':compliant,'sop_deviations':deviations,
        'ai_deviation_explanation':'Exploratory refinement level; original SOP deviations are retained without approval.'})
    write(m8/'mesh_report.json',quality.model_dump(mode='json'))
    build_calculix_deck(DvpLoadCase.model_validate(case),cid,mesh,sets,artifact.tagged_regions,quality,m8/f'{cid}_{case_id}.inp',project=project)
    preflight=run_m8_preflight(m8,cid,[case],project=project)
    write_deck_manifest(target,cid,[case],preflight)
    write(target/'workbench_result.json',{'exit_code':0,'finished_at':stamp(),'scope':'Exploratory linked CAE refinement; no engineering approval'})
    return quality,case,mesh

def solve_level(target,activity,timeout,max_rss_mb):
    import psutil
    from modules.m7_dvp.evidence import solve_and_record
    cancelled=threading.Event();finished=threading.Event();reason=[];peak=[0.]
    own=psutil.Process()
    def watch():
        while not finished.wait(.25):
            try:
                children=own.children(recursive=True)
                solver_rss=sum(p.memory_info().rss for p in children if p.is_running()
                    and Path(p.cwd()).resolve().is_relative_to(target.resolve()))/1024**2
                peak[0]=max(peak[0],solver_rss)
                if solver_rss>max_rss_mb or psutil.virtual_memory().available<180*1024**2:
                    reason.append('Solver exceeded its RAM budget or system memory reserve.');cancelled.set();return
            except psutil.Error:pass
    threading.Thread(target=watch,daemon=True).start()
    try:
        record=solve_and_record(target,activity,allow_exploratory=True,static_solver='ITERATIVE CHOLESKY',
            timeout_s=timeout,cancel=cancelled,log_path=target/'calculix-refinement.log')
    finally:finished.set()
    return record,peak[0],reason

def parallel_resume(source,sizes,max_rss_mb=1000,timeout=900,max_nodes=260000,conforming_clamps=False):
    """Two independent mesh solves share no files and keep their own RAM guard."""
    from concurrent.futures import ThreadPoolExecutor,as_completed
    from workbench import simulation_view as sim
    from schemas.pipeline import MeshQualityReport
    from modules.downstream.common import source as source_artifact
    import numpy as np
    source=Path(source).resolve();destination=source/'full_refinement/report.json'
    report=read(destination)
    if not report or report['case_id']!='PER_STIFF_Z' or len(sizes)!=2:raise ValueError('Resume requires an existing vertical-case study and exactly two finer meshes.')
    check_meshing_method(report,conforming_clamps)
    report['meshing_method']=meshing_method(conforming_clamps)
    for level in report.get('levels',[]):
        if level.get('meshing_method',report['meshing_method'])!=report['meshing_method']:
            raise ValueError('Saved level uses a different clamp meshing method.')
        level['meshing_method']=report['meshing_method']
    if active_jobs():raise ValueError('A refinement worker is already active.')
    report.update(status='RUNNING',pid=os.getpid(),finished_at=None,phase='Preparing two independent finer meshes',converged=False,
        reason='Two independent full CalculiX meshes run in parallel; all three predeclared response changes and the original mesh SOP must pass.')
    write(destination,report)
    tag=datetime.now().strftime('%H%M%S');first=len(report['levels'])+1
    futures={};failed=[]
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for offset,size in enumerate(sizes):
                index=first+offset
                # Reuse only the unsolved mesh prepared by this study before its
                # conservative node cap was reached; verify CAD, case and size.
                previous_base=report['levels'][-1]['run_id'].rsplit('-l',1)[0]
                prepared=ROOT/'runs'/f'{previous_base}-l{index}'
                meta=read(prepared/'full_refinement_parent.json',{})
                _,artifact=source_artifact(source)
                reusable=(offset==0 and meta.get('source_run')==source.name and meta.get('mesh_size_mm')==size
                    and meta.get('meshing_method','legacy_node_radius_cutoff')==meshing_method(conforming_clamps)
                    and not list((prepared/'verification_evidence').glob('*.json'))
                    and (prepared/'m8_cae/mesh_report.json').is_file()
                    and digest(Path(artifact.step_path))==digest(prepared/'m4_concepts'/Path(artifact.step_path).name))
                if reusable:
                    target=prepared;quality=MeshQualityReport.model_validate(read(target/'m8_cae/mesh_report.json'))
                    case=read(target/'m7_dvp/dvp_package.json')['cae_load_cases'][0]
                    mesh=target/'m8_cae'/f'{quality.concept_id}_mesh.inp'
                else:
                    target=ROOT/'runs'/f'{source.name}-fea-{tag}-l{index}'
                    quality,case,mesh=prepare(source,target,size,report['case_id'],conforming_clamps=conforming_clamps)
                if quality.node_count>max_nodes:raise RuntimeError(f'Level {index} exceeds the {max_nodes} node budget.')
                report['phase']=f'Solving finer levels in parallel; prepared level {index} ({quality.node_count} nodes)';write(destination,report)
                future=pool.submit(solve_level,target,case['dvp_id'],timeout,max_rss_mb)
                futures[future]=(target,quality,case,mesh,size,index)
                print(report['phase'],flush=True)
            for future in as_completed(futures):
                target,quality,case,mesh,size,index=futures[future]
                record,peak,reasons=future.result()
                if not record.get('solver_result',{}).get('completed'):
                    failed.append(' '.join(reasons) or record.get('observed_result','Solver failed.'));continue
                data=sim.view(target,report['case_id'])
                if data['status']!='FIELDS_AVAILABLE':raise RuntimeError('Retained nodal fields failed validation.')
                vm=data['fields']['von_mises']['values'];u=data['fields']['displacement']['magnitude']
                metrics={'max_displacement_mm':max(u),'von_mises_p99_MPa':float(np.percentile(vm,99)),'max_von_mises_MPa':max(vm)}
                level={'index':index,'run_id':target.name,'mesh_size_mm':size,'node_count':quality.node_count,'element_count':quality.element_count,
                    'mesh_sha256':digest(mesh),'metrics':metrics,'solver_peak_rss_mb':peak,'record_file':record['file'],
                    'field_provenance':data['provenance'],'sop_deviations':quality.sop_deviations,'status':'COMPLETED',
                    'meshing_method':meshing_method(conforming_clamps)}
                report['levels'].append(level);report['levels'].sort(key=lambda x:x['index']);report['comparisons']=comparisons(report['levels'])
                write(destination,report);print(json.dumps({'level':index,'metrics':metrics,'peak_mb':peak,'run':target.name}),flush=True)
                del data,vm,u
                for name in ('_read_input','_surface','_frd_index'):
                    getattr(sim,name).cache_clear()
        recent=report['comparisons'][-2:]
        report['metric_convergence']={k:len(recent)==2 and all(r['effective_refinement'] and r['relative_changes'][k]<=.05 for r in recent) for k in METRICS}
        report['response_converged']=all(report['metric_convergence'].values())
        report['sop_compliant']=not report['levels'][-1]['sop_deviations']
        report['converged']=not failed and report['response_converged'] and report['sop_compliant']
        report['status']='RESOURCE_LIMIT' if failed else 'CONVERGED' if report['converged'] else 'NOT_CONVERGED'
        if failed:report['reason']='; '.join(failed)
    except Exception as error:
        import traceback
        traceback.print_exc();report.update(status='FAILED',reason=str(error))
    finally:
        report['finished_at']=stamp();write(destination,report)
    print(json.dumps({'status':report['status'],'levels':len(report['levels']),'metric_convergence':report.get('metric_convergence')}),flush=True)
    return report

def run(source,sizes,case_id='PER_STIFF_Z',max_nodes=120000,max_rss_mb=1250,timeout=600,resume=False,conforming_clamps=False):
    from workbench.simulation_view import view
    import numpy as np
    source=Path(source).resolve()
    destination=source/'full_refinement/report.json'
    previous=read(destination,{}) if resume else {}
    tag=datetime.now().strftime('%H%M%S')
    report={'source_run':source.name,'case_id':case_id,'status':'RUNNING','started_at':stamp(),'levels':[],'comparisons':[],
            'tolerance_relative':.05,'required_successive_comparisons':2,'converged':False,'pid':os.getpid(),
            'metrics':list(METRICS),'reason':'Full CalculiX exploratory refinement; original CAD, material, load and fixtures retained.',
            'limits':{'max_nodes':max_nodes,'solver_rss_mb':max_rss_mb,'timeout_per_case_s':timeout},
            'engineering_approval':False,'meshing_method':meshing_method(conforming_clamps)}
    if previous.get('source_run')==source.name and previous.get('case_id')==case_id:
        check_meshing_method(previous,conforming_clamps)
        report['levels']=copy.deepcopy(previous.get('levels',[]))
        for level in report['levels']:
            if level.get('meshing_method',report['meshing_method'])!=report['meshing_method']:
                raise ValueError('Saved level uses a different clamp meshing method.')
            level['meshing_method']=report['meshing_method']
        report['comparisons']=comparisons(report['levels'])
    write(destination,report)
    try:
        for size in sizes:
            if any(level['mesh_size_mm']==size for level in report['levels']):continue
            index=len(report['levels'])+1
            report['phase']=f'Meshing level {index} at {size:g} mm';write(destination,report);print(report['phase'],flush=True)
            target=ROOT/'runs'/f'{source.name}-fea-{tag}-l{index}'
            quality,case,mesh=prepare(source,target,size,case_id,conforming_clamps=conforming_clamps)
            if quality.node_count>max_nodes:
                report.update(status='RESOURCE_LIMIT',reason=f'Next mesh has {quality.node_count} nodes, exceeding the {max_nodes} node budget.');break
            report['phase']=f'Solving level {index}: {quality.node_count} nodes';write(destination,report);print(report['phase'],flush=True)
            record,peak,reason=solve_level(target,case['dvp_id'],timeout,max_rss_mb)
            result=record.get('solver_result',{})
            if not result.get('completed'):
                report.update(status='RESOURCE_LIMIT' if reason else 'FAILED',reason=' '.join(reason) or record.get('observed_result') or str(result));break
            fields=view(target,case_id)
            if fields['status']!='FIELDS_AVAILABLE':raise RuntimeError('Saved nodal fields are unavailable: '+str(fields.get('warnings')))
            vm=fields['fields']['von_mises']['values'];u=fields['fields']['displacement']['magnitude']
            metrics={'max_displacement_mm':max(u),'von_mises_p99_MPa':float(np.percentile(vm,99)),'max_von_mises_MPa':max(vm)}
            level={'index':index,'run_id':target.name,'mesh_size_mm':size,'node_count':quality.node_count,'element_count':quality.element_count,
                   'mesh_sha256':digest(mesh),'metrics':metrics,'solver_peak_rss_mb':peak,'record_file':record['file'],
                   'field_provenance':fields['provenance'],'sop_deviations':quality.sop_deviations,'status':'COMPLETED',
                   'meshing_method':meshing_method(conforming_clamps)}
            report['levels'].append(level);report['comparisons']=comparisons(report['levels'])
            recent=report['comparisons'][-2:]
            report['metric_convergence']={k:len(recent)==2 and all(r['effective_refinement'] and r['relative_changes'][k]<=.05 for r in recent) for k in METRICS}
            report['converged']=len(recent)==2 and all(r['within_tolerance'] for r in recent)
            write(destination,report);print(json.dumps({'level':index,'run':target.name,'metrics':metrics,'peak_mb':peak,'converged':report['converged']}),flush=True)
            report['response_converged']=report['converged']
            report['sop_compliant']=quality.sop_compliant
            report['converged']=report['response_converged'] and quality.sop_compliant
            if report['response_converged'] and not quality.sop_compliant:
                report['reason']='Response changes meet 5%, but original SOP mesh criteria still require refinement.'
            if report['converged']:report['status']='CONVERGED';break
        else:report['status']='NOT_CONVERGED'
        if report['status']=='RUNNING':report['status']='NOT_CONVERGED'
    except Exception as error:
        import traceback
        traceback.print_exc();report.update(status='FAILED',reason=f'{type(error).__name__}: {error}')
    finally:
        report['finished_at']=stamp();write(destination,report)
    print(json.dumps({'status':report['status'],'levels':len(report['levels']),'reason':report['reason']}),flush=True)
    return report

def cli_parser():
    p=argparse.ArgumentParser();p.add_argument('source');p.add_argument('--sizes',nargs='+',type=float,default=[4.8,4,3.2,2.8,2.4,2,1.8,1.6]);p.add_argument('--max-rss-mb',type=int,default=1250);p.add_argument('--max-nodes',type=int,default=120000);p.add_argument('--timeout',type=int,default=600);p.add_argument('--resume',action='store_true');p.add_argument('--parallel',action='store_true')
    p.add_argument('--conforming-clamps',action='store_true',help='Imprint existing clamp radii into the CAD mesh; use a separate refinement study.')
    return p

if __name__=='__main__':
    a=cli_parser().parse_args()
    for name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','CCX_NPROC_STIFFNESS','CCX_NPROC_EQUATION_SOLVER','CCX_NPROC_RESULTS'):os.environ[name]='4'
    if a.parallel:parallel_resume(ROOT/'runs'/a.source,a.sizes,max_nodes=a.max_nodes,max_rss_mb=a.max_rss_mb,timeout=a.timeout,conforming_clamps=a.conforming_clamps)
    else:run(ROOT/'runs'/a.source,a.sizes,max_nodes=a.max_nodes,max_rss_mb=a.max_rss_mb,timeout=a.timeout,resume=a.resume,conforming_clamps=a.conforming_clamps)
