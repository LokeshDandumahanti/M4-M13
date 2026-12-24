"""Conditional final-hole position from a proposed datum-located drilling route."""
import math
import numpy as np
from pydantic import BaseModel,ConfigDict,Field


class PostFormingHole(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)
    tag:str=Field(min_length=1)
    operation:str='drill_from_solid_after_forming'
    fixture_sigma_mm:float=Field(gt=0)
    machining_sigma_mm:float=Field(gt=0)
    process_reference:str=Field(min_length=1)


def evaluate(spec,diameter,samples,seed,target):
    from .tolerance_chain import probability_row
    if spec.operation!='drill_from_solid_after_forming':
        raise ValueError('Only drilling from solid is modeled; pre-pierced holes need stock/cleanup analysis.')
    sigma=math.hypot(spec.fixture_sigma_mm,spec.machining_sigma_mm)
    rng=np.random.default_rng(seed)
    error=rng.normal(0,spec.fixture_sigma_mm,(samples,2))+rng.normal(0,spec.machining_sigma_mm,(samples,2))
    diametrical=2*np.linalg.norm(error,axis=1)
    result=probability_row(diametrical,diameter,target)
    result.update(tag=spec.tag,position_diameter_mm=diameter,
                  required_probability=target,
                  analytic_pass_probability=1-math.exp(-diameter**2/(8*sigma**2)),
                  combined_transverse_sigma_mm=sigma,
                  p99_radial_error_mm=float(np.quantile(diametrical,.99)/2),
                  process_validated=False,process_reference=spec.process_reference,
                  operation=spec.operation,assumed_fixture_sigma_mm=spec.fixture_sigma_mm,
                  route=['form', 'locate final A/B/C datums', 'drill final hole from solid',
                         'deburr and inspect', 'nut welding', 'coating'],
                  assumed_machining_sigma_mm=spec.machining_sigma_mm,
                  method='Final hole drilled from solid after forming in a fixture locating on final A/B/C datums. Independent centred normal fixture and machining errors in two transverse directions.',
                  limitations=['Proposed process capability, not measured capability.',
                    'Final hole position is generated after forming; original bend scatter is retained for part shape and coplanarity.',
                    'Actual A/B/C locating, access, hole-axis alignment, clamp distortion, size tolerance, burr control and capability trials require review.'])
    result['limitations'].append('Added fixture, drilling and inspection costs require a new costing review; prior optimization cost excludes this route change.')
    return result


def apply_post_forming(report,cfg):
    if not cfg.post_forming_holes:return report
    for index,spec in enumerate(cfg.post_forming_holes):
        old=next((h for h in report.get('holes',[]) if h['tag']==spec.tag),None)
        if old is None:raise ValueError('Post-forming proposal must identify a modeled hole: '+spec.tag)
        diameter=old.get('position_diameter_mm',cfg.position_diameter_mm)
        result=evaluate(spec,diameter,cfg.samples,cfg.seed+index,cfg.minimum_fit_probability)
        old['before_post_forming']=dict(old)
        old.update({k:v for k,v in result.items() if k!='limitations'})
        old['status']='PROPOSED'
        old['predicted_status']=result['status']
        old['limitations']=result['limitations']
    report['post_forming_proposal']={'status':'PROPOSED','process_validated':False,
        'bend_scatter_unchanged':True,'customer_position_tolerance_unchanged':True}
    report['status']='REVIEW_REQUIRED';report['review_ready']=False
    report.setdefault('open_items',[]).append('Post-forming final-hole capability is assumed. Validate datum fixture, drill access and measured process capability before accepting this route.')
    return report
