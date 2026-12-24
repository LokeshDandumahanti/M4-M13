"""M10: repeatable DOE, held-out surrogate validation and exact gauge endpoints.

The nominal gauge is a design variable. Manufacturing tolerance endpoints are
physical gauges, not new nominal material specifications, and are never clamped.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from .common import folder, now, save_report, source, write

METRICS = {'stress':'coarse_max_von_mises_MPa', 'first_mode':'coarse_first_mode_Hz',
           'stiffness_z':'coarse_vertical_stiffness_kN_mm', 'stiffness_x':'coarse_fore_aft_stiffness_kN_mm'}
ENDPOINT_POLICY = ('Nominal and minimum gauge: forming, mass and structural screening gates. '
                   'Maximum gauge: mass gate; its forming findings are also reported, not silently passed. '
                   'These exploratory screens do not establish nonlinear or installed-assembly validity.')
STUDIES=Path(__file__).resolve().parents[2]/'studies'


def report_profile():
    import yaml
    registry=STUDIES/'profiles.json'
    if not registry.is_file():raise ValueError('The attributed study profile registry is missing.')
    entry=json.loads(registry.read_text(encoding='utf-8')).get('report_c7b',{})
    study=(STUDIES/entry.get('study','')).resolve()
    if not study.is_relative_to(STUDIES.resolve()) or not study.is_file():
        raise ValueError('The registered reproduction study file is missing or outside studies/.')
    value=yaml.safe_load(study.read_text(encoding='utf-8'))
    if not isinstance(value,dict) or value.get('project')!=entry.get('project') or not value.get('variables'):
        raise ValueError('The reproduction study does not match its registered project.')
    value['_source_file']=study
    return value


def fit_surrogates(x, responses, seed=42, folds=5):
    """Use seeded held-out folds; retain real LOO diagnostics for small legacy studies."""
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import Matern, WhiteKernel, ConstantKernel
    from sklearn.model_selection import KFold, LeaveOneOut, cross_val_predict
    from sklearn.metrics import r2_score
    x=np.asarray(x,dtype=float)
    if x.ndim!=2 or len(x)<3 or not np.all(np.isfinite(x)):
        raise ValueError('Surrogate fitting needs at least three finite parameter vectors.')
    count=min(int(folds),len(x))
    if count<2:raise ValueError('Cross-validation needs at least two folds.')
    models,errors={},{}
    for metric,values in responses.items():
        y=np.asarray(values,dtype=float)
        if y.shape!=(len(x),) or not np.all(np.isfinite(y)):
            raise ValueError('Every surrogate response must contain one finite value per vector.')
        kernel=ConstantKernel(1.0,(1e-3,1e3))*Matern(length_scale=np.ones(x.shape[1]),nu=2.5)+WhiteKernel(1e-6,(1e-10,1e-2))
        model=GaussianProcessRegressor(kernel=kernel,normalize_y=True,random_state=seed,alpha=1e-9)
        predicted=cross_val_predict(model,x,y,cv=KFold(count,shuffle=True,random_state=seed))
        residual=predicted-y
        rmse=float(np.sqrt(np.mean(residual**2)))
        spread=float(np.ptp(y))
        error={'cv_method':'seeded_k_fold','validation_folds':count,'cv_rmse':rmse,
               'cv_max_abs_error':float(np.max(np.abs(residual))),
               'cv_r2':float(r2_score(y,predicted)) if spread>0 else None,
               'cv_rmse_percent_range':100*rmse/spread if spread>0 else None,
               'samples':len(y),'loo_rmse':None,'loo_max_abs_error':None}
        if len(x)<=12:
            loo=cross_val_predict(model,x,y,cv=LeaveOneOut())-y
            error.update(loo_rmse=float(np.sqrt(np.mean(loo**2))),loo_max_abs_error=float(np.max(np.abs(loo))))
        model.fit(x,y)
        models[metric],errors[metric]=model,error
    return models,errors


def gauge_values(nominal,tolerance):
    if not math.isfinite(nominal) or not math.isfinite(tolerance) or tolerance<0 or nominal-tolerance<=0:
        raise ValueError('Gauge tolerance needs finite positive minimum thickness.')
    return {'nominal':float(nominal),'minimum':float(nominal-tolerance),'maximum':float(nominal+tolerance)}


def evaluate_endpoints(nominal,tolerance,evaluator,*,robust=True):
    """Public numerical seam: exactly evaluate physical gauges without clamping."""
    gauges=gauge_values(nominal,tolerance) if robust else {'nominal':float(nominal)}
    results={}
    for label,value in gauges.items():
        try:
            result=evaluator(label,value)
            results[label]={'thickness_mm':value,**result}
        except Exception as exc:
            results[label]={'thickness_mm':value,'status':'FAILED','error':str(exc),'dfm_pass':False,'mass_pass':False}
    required=[results[key] for key in ('nominal','minimum') if key in results]
    passed=bool(required) and all(r.get('status')=='ELIGIBLE' for r in required)
    if robust:passed &= bool(results['maximum'].get('mass_pass'))
    return results,'ELIGIBLE' if passed else 'FLAGGED'


def physical_project(project,thickness):
    """Keep the approved nominal specification intact during an explicit gauge study."""
    adjusted=copy.copy(project)
    adjusted.requirements=copy.deepcopy(project.requirements)
    material=adjusted.requirements
    for part in project.spec.material.source.split('.'):material=material[part]
    low,high=material['thickness_range_mm']
    material['thickness_range_mm']=[min(low,thickness),max(high,thickness)]
    return adjusted


def configured_variables(project,base,cfg):
    from .contracts import Variable
    if getattr(cfg,'study_profile','custom')=='report_c7b':
        study=report_profile()
        required={'thickness_mm','side_flange_height_mm','side_flange_end_height_mm','bolt_from_web_mm'}
        if project.id!=study['project'] or not required<=set(project.family.template(base.template_name).editable):
            raise ValueError('The report profile needs its registered project and supported template parameters.')
        if cfg.variables:raise ValueError('Clear custom parameter bounds when using the original study profile.')
        return {name:Variable.model_validate(bounds) for name,bounds in study['variables'].items()}
    if cfg.variables:return cfg.variables
    return {'thickness_mm':Variable(low=max(2.0,base.thickness_mm-0.2),high=base.thickness_mm),
            'base_width_mm':Variable(low=base.base_width_mm,high=base.base_width_mm+1)}


def generate(run,settings):
    import joblib
    from scipy.optimize import differential_evolution
    from scipy.stats import qmc
    from modules.m4_concepts.templates import generate_concept
    from modules.m5_screening.screener import screen_concepts
    project,base=source(run)
    cfg=settings.optimisation
    profile=report_profile() if getattr(cfg,'study_profile','custom')=='report_c7b' else None
    seed=int(profile['seed']) if profile else cfg.seed
    robust=bool(getattr(cfg,'robust_endpoints',True))
    tolerance=float(getattr(cfg,'sheet_thickness_tolerance_mm',0.35))
    folds=int(getattr(cfg,'validation_folds',5))
    variables=configured_variables(project,base.parameters,cfg)
    if len(variables)>=cfg.samples-1:raise ValueError('DOE needs at least two more samples than variable dimensions.')
    editable=set(project.family.template(base.parameters.template_name).editable)
    if unknown:=set(variables)-editable:raise ValueError('Unsupported optimisation variables: '+', '.join(sorted(unknown)))
    if cfg.objective=='cost' and (cfg.material_cost_per_kg is None or cfg.conversion_cost_per_part is None or not cfg.cost_reference):
        raise ValueError('Cost optimisation needs material/conversion rates and their source reference.')
    names=list(variables)
    low=np.array([variables[n].low for n in names]);high=np.array([variables[n].high for n in names])
    for vector in (low,high):project.concept({**base.parameters.model_dump(),**dict(zip(names,map(float,vector)))})
    target=folder(run,'M10');target.mkdir(parents=True,exist_ok=True)
    points=qmc.scale(qmc.LatinHypercube(len(names),seed=seed).random(cfg.samples),low,high)
    if profile:points=np.round(points,3)
    nominal=np.array([getattr(base.parameters,name) for name in names])
    # The original study is a pure seeded Latin hypercube, rounded to 0.001 mm.
    if not profile and np.all(nominal>=low) and np.all(nominal<=high):points[0]=nominal
    trials=[]
    limits=[(c.metric,c.operator,float(project.lookup(c.limit))) for c in project.spec.screening.checks]
    metric_objective='mass_g' if cfg.objective=='mass' else 'cost_per_part'

    def evaluate(vector,label):
        values=dict(zip(names,map(float,vector)))
        trial={'id':label,'parameters':values,'status':'FAILED'};trials.append(trial)
        print('M10 '+label+' '+str(values),flush=True)
        try:
            params=project.concept({**base.parameters.model_dump(),**values,'concept_id':base.parameters.concept_id+'_'+label})
            def evaluate_gauge(state,thickness):
                # model_copy is deliberate: family limits constrain NOMINAL design
                # gauge. The checked nominal remains in full_parameters unchanged.
                physical=params if state=='nominal' else params.model_copy(update={'thickness_mm':thickness,'concept_id':params.concept_id+'_'+state})
                gauge_project=project if state=='nominal' else physical_project(project,thickness)
                out=target/'trials'/label/state
                cad,dfm=generate_concept(physical,out/'cad',project=gauge_project)
                result={'mass_g':cad.mass_g,'mass_pass':cad.mass_g<=project.mass_limit_g,
                        'dfm_pass':dfm.passed,'dfm_violations':dfm.violations,'dfm_unevaluated':dfm.unevaluated_checks,
                        'status':'CAD_ONLY','step':Path(cad.step_path).relative_to(run).as_posix()}
                result['cost_per_part']=(cad.mass_g/1000*cfg.material_cost_per_kg+cfg.conversion_cost_per_part
                     if cfg.material_cost_per_kg is not None and cfg.conversion_cost_per_part is not None else None)
                if cfg.structural and state!='maximum':
                    score=screen_concepts([(cad,dfm)],out/'screening',gauge_project).scores[0]
                    result.update({key:getattr(score,field) for key,field in METRICS.items()})
                    result.update(status=score.gate_status,checks=[c.model_dump() for c in score.gate_checks])
                elif state=='maximum':
                    result['status']='MASS_PASS' if result['mass_pass'] else 'MASS_FAIL'
                    result['structural_scope']='Not required by this endpoint policy; inspect nominal/minimum structural checks.'
                return result
            endpoints,status=evaluate_endpoints(params.thickness_mm,tolerance,evaluate_gauge,robust=robust)
            trial.update(endpoints['nominal'])
            trial.update(status=status if cfg.structural else 'CAD_ONLY',endpoint_results=endpoints,
                         full_parameters=params.model_dump(),nominal_thickness_mm=params.thickness_mm)
        except Exception as exc:trial['error']=str(exc)
        write(target/'trials'/label/'trial.json',trial)
        write(target/'progress.json',{'trials':trials,'updated_at':now(),'nominal_trials_completed':len(trials),
                                      'nominal_trials_planned':cfg.samples,'endpoint_policy':ENDPOINT_POLICY})
        return trial

    for index,vector in enumerate(points):evaluate(vector,f'doe-{index:02d}')
    states=['nominal','minimum'] if robust else ['nominal']
    successful=[t for t in trials if all(t.get('endpoint_results',{}).get(state,{}).get(metric) is not None
                  for state in states for metric in METRICS)
                  and (not robust or t.get('endpoint_results',{}).get('maximum',{}).get('mass_g') is not None)]
    errors,models={},{}
    responses=[metric_objective]+[state+':'+metric for state in states for metric in METRICS]
    if robust:responses+=['maximum:mass_g']
    def response(trial,key):
        state,metric=key.split(':',1) if ':' in key else ('nominal',key)
        return trial['endpoint_results'][state][metric]
    if len(successful)>=max(len(names)+2,folds):
        x=(np.array([[t['parameters'][n] for n in names] for t in successful])-low)/(high-low)
        models,errors=fit_surrogates(x,{key:[response(t,key) for t in successful] for key in responses},0 if profile else seed,folds)
        joblib.dump({'models':models,'variables':names,'low':low,'high':high,'errors':errors,'endpoint_policy':ENDPOINT_POLICY},target/'surrogate.joblib')
        def prediction(key,vector):
            value,sd=models[key].predict(np.asarray(vector).reshape(1,-1),return_std=True)
            return float(value[0]),float(sd[0])*1.96+errors[key]['cv_rmse']
        def objective(vector):
            value,_=prediction(metric_objective,vector);penalty=0.0
            for state in states:
                for key,operator,limit in limits:
                    estimate,error=prediction(state+':'+key,vector)
                    bound=estimate-error if operator=='>=' else estimate+error
                    violation=limit-bound if operator=='>=' else bound-limit
                    penalty+=max(0,violation/max(abs(limit),1e-9))**2
            if robust:
                mass,error=prediction('maximum:mass_g',vector)
                penalty+=max(0,(mass+error-project.mass_limit_g)/project.mass_limit_g)**2
            return value+1e6*penalty
        result=differential_evolution(objective,[(0,1)]*len(names),seed=seed,maxiter=40,popsize=8,polish=True)
        evaluate(low+result.x*(high-low),'surrogate-confirmation')
    eligible=[t for t in trials if t['status']=='ELIGIBLE']
    chosen=min(eligible,key=lambda t:t[metric_objective]) if eligible else None
    robustness=scatter_check(chosen,models,errors,names,low,high,limits,cfg,states,project.mass_limit_g)
    confirmation=confirm_full(run,project,chosen,cfg) if chosen and cfg.confirm_full_fea else None
    with (target/'trade_off.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        columns=['id','status','mass_g','cost_per_part',*names,*METRICS,'minimum_mass_g','maximum_mass_g','minimum_first_mode_Hz']
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader()
        for t in trials:
            endpoints=t.get('endpoint_results',{})
            writer.writerow({**t,**t['parameters'],'minimum_mass_g':endpoints.get('minimum',{}).get('mass_g'),
                             'maximum_mass_g':endpoints.get('maximum',{}).get('mass_g'),
                             'minimum_first_mode_Hz':endpoints.get('minimum',{}).get('first_mode')})
    chart(trials,target/'trade_off.svg')
    open_items=[]
    if not cfg.structural:open_items.append('CAD-only DOE: no structural feasibility or optimum established.')
    if not models:open_items.append('Insufficient complete endpoint FEA samples for held-out surrogate validation.')
    if not chosen:open_items.append('No trial clears the declared gauge endpoint screening policy.')
    if not confirmation or not confirmation.get('all_numeric_checks_pass'):open_items.append('Full per-case CalculiX confirmation is pending, failed or contains unevaluated checks.')
    if chosen and chosen.get('endpoint_results',{}).get('maximum',{}).get('dfm_pass') is False:
        open_items.append('Maximum-gauge forming deviations exist. This study enforces nominal/minimum forming only; resolve thick-sheet tooling feasibility before release.')
    if robustness['status']=='NOT_EVALUATED' or robustness.get('outside_doe') or robustness.get('passing_fraction',0)<.9973:
        open_items.append('Measured thickness/yield scatter is incomplete or below the provisional 99.73% screening target.')
    files=[p for p in target.rglob('*') if p.is_file() and p.name not in {'report.json','review.json','progress.json'}]
    return save_report(run,'M10',settings,{'status':'REVIEW_REQUIRED','review_ready':bool(chosen and models),
        'optimum_validated':bool(chosen and confirmation and confirmation.get('all_numeric_checks_pass') and not open_items),
        'review_scope':'Approval selects an exploratory trade-off, not a release-valid or fully validated optimum.',
        'selection_note':'Continue downstream on the linked full-confirmation run. Nominal/minimum forming and structure, plus maximum-gauge mass, are the enforced endpoint checks.',
        'study_profile':getattr(cfg,'study_profile','custom'),'endpoint_policy':ENDPOINT_POLICY,'trials':trials,
        'effective_seed':seed,
        'profile_source':{'file':profile['_source_file'].relative_to(STUDIES.parent).as_posix(),'sha256':hashlib.sha256(profile['_source_file'].read_bytes()).hexdigest(),
                          'author':'upstream','canonical_base_concept':profile['base_concept'],
                          'method_note':'Original study bounds/DOE seed and rounding; enhanced endpoint engine uses exact thick-gauge CAD mass and endpoint-trained conservative surrogates. Use the attributed canonical M10 module for exact original-algorithm replay.'} if profile else None,
        'nominal_samples':cfg.samples,'successful_endpoint_samples':len(successful),'validation_folds':folds,
        'variables':{k:v.model_dump() for k,v in variables.items()},'surrogate_error':errors,
        'suggested_trial':chosen,'robustness':robustness,'confirmation':confirmation,'open_items':open_items},files)


def scatter_check(chosen,models,errors,names,low,high,limits,cfg,states,mass_limit):
    if not (chosen and models and 'thickness_mm' in names and cfg.thickness_sigma_mm and cfg.yield_sigma_MPa):
        return {'status':'NOT_EVALUATED','reason':'Supply measured thickness/yield scatter and include thickness in the DOE. Deterministic gauge endpoints are reported separately.'}
    rng=np.random.default_rng(cfg.seed)
    vectors=np.tile([chosen['parameters'][name] for name in names],(cfg.robustness_samples,1))
    vectors[:,names.index('thickness_mm')]+=rng.normal(0,cfg.thickness_sigma_mm,len(vectors))
    inside=np.all((vectors>=low)&(vectors<=high),axis=1)
    normal=(vectors-low)/(high-low);passing=inside.copy()
    # Shared yield samples are reused across endpoint stress limits.
    yield_draws={key:rng.normal(limit,cfg.yield_sigma_MPa,len(vectors)) for key,_,limit in limits if key=='stress'}
    for state in states:
        for key,op,limit in limits:
            response=state+':'+key
            mean,sd=models[response].predict(normal,return_std=True)
            allowance=1.96*sd+errors[response]['cv_rmse'];bound=yield_draws.get(key,limit)
            passing &= (mean-allowance>=bound) if op=='>=' else (mean+allowance<bound if op=='<' else mean+allowance<=bound)
    if 'maximum:mass_g' in models:
        mean,sd=models['maximum:mass_g'].predict(normal,return_std=True)
        passing &= mean+1.96*sd+errors['maximum:mass_g']['cv_rmse']<=mass_limit
    return {'status':'EXPLORATORY','samples':len(vectors),'passing_fraction':float(np.mean(passing)),
            'outside_doe':int(np.sum(~inside)),'note':'Out-of-domain samples count as unverified. Elastic endpoint surrogates; yield scatter affects stress limits only.'}


def confirm_full(run,project,chosen,cfg):
    """Keep failed/OOM confirmation visible instead of losing the successful DOE."""
    from orchestrator import run_m4_to_m8_pipeline
    from modules.m7_dvp.evidence import read_plan,solve_and_record
    from modules.m9_results.assess import assess_run
    from schemas.pipeline import ConceptParameters
    gauge='minimum' if getattr(cfg,'robust_endpoints',True) else 'nominal'
    confirmed=run.parent/(run.name+'-m10-'+gauge+'-'+now().replace(':','').replace('-','').split('.')[0])
    value={'run_id':confirmed.name,'status':'FAILED','all_numeric_checks_pass':False,'engineering_release':False,'cases':[]}
    try:
        parameters=dict(chosen['full_parameters'])
        if gauge=='minimum':
            parameters['thickness_mm']=chosen['endpoint_results']['minimum']['thickness_mm']
            parameters['concept_id']+='_full_minimum'
        value.update(confirmed_gauge=gauge,thickness_mm=parameters['thickness_mm'])
        run_m4_to_m8_pipeline(confirmed,concept_parameters=[project.concept(parameters)],project=project)
        write(confirmed/'workbench_request.json',{'created_at':now(),'gated':False,'source_run':run.name,'source_stage':'M10',
                                                  'gauge_basis':gauge,'nominal_parameters':chosen['full_parameters']})
        plan,_=read_plan(confirmed)
        for activity in plan['cae_load_cases']:
            try:
                record=solve_and_record(confirmed,activity['dvp_id'],allow_exploratory=True,timeout_s=3600,fast=True)
                solver=record.get('solver_result') or {}
                value['cases'].append({'activity':activity['dvp_id'],'outcome':record.get('outcome'),
                                       'completed':bool(solver.get('completed')),'message':solver.get('message','')[-1500:]})
            except Exception as exc:value['cases'].append({'activity':activity['dvp_id'],'completed':False,'error':str(exc)})
        assessment=assess_run(confirmed)
        value.update(summary=assessment.summary,status='COMPLETED' if all(c['completed'] for c in value['cases']) else 'INCOMPLETE',
                     all_numeric_checks_pass=bool(assessment.cases) and all(c.acceptance_outcome=='PASS' for c in assessment.cases))
        value['memory_limited']=any(any(term in str(c).lower() for term in ('out of memory','cannot allocate','bad_alloc','memoryerror')) for c in value['cases'])
    except Exception as exc:
        value['error']=str(exc)
        value['memory_limited']=isinstance(exc,MemoryError) or any(term in str(exc).lower() for term in ('memory','allocat','bad_alloc'))
    return value


def chart(trials,path):
    points=[t for t in trials if t.get('mass_g') is not None]
    if not points:
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="760" height="200"><text x="20" y="40">No valid CAD trials.</text></svg>');return
    masses=[t['mass_g'] for t in points];low,high=min(masses),max(masses)
    elements=['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="320" viewBox="0 0 760 320">',
              '<rect width="760" height="320" fill="white"/><text x="24" y="28" font-family="sans-serif" font-size="17">M10 nominal CAD mass (g); green = declared endpoint gates clear</text>']
    for i,t in enumerate(points):
        x=60+i*650/max(1,len(points)-1);y=250-(t['mass_g']-low)/max(1,high-low)*170
        color='#16806a' if t['status']=='ELIGIBLE' else '#b34a31'
        elements.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="4" fill="{color}"><title>{t["id"]}: {t["mass_g"]:.2f} g</title></circle>')
    elements.append(f'<text x="24" y="300" font-size="12">Mass range {low:.2f}–{high:.2f} g; see CSV for every endpoint and trial.</text></svg>')
    path.write_text(''.join(elements),encoding='utf-8')
