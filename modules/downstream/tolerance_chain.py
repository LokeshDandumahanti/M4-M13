"""M13 rigid-panel bend tolerance propagation.

Nominal points and hinge axes are already in the formed CAD frame. Only bend
*errors* are applied; nominal bend angles are never applied a second time.
For a chain [parent, child], T_parent(T_child(point)) transports the child's
axis with the parent. All normal distributions are centred and untruncated.
"""
from __future__ import annotations

import math
from typing import Literal

import numpy as np
from .post_forming import PostFormingHole
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class BendSpec(_Strict):
    id: str = Field(min_length=1)
    origin_mm: tuple[float, float, float]
    axis: tuple[float, float, float]
    angle_deg: float = Field(gt=-180, lt=180)
    half_tolerance_deg: float | None = Field(default=None, ge=0, le=10)

    @model_validator(mode='after')
    def nonzero_axis(self):
        if sum(v*v for v in self.axis)<1e-12:
            raise ValueError('A bend axis cannot be zero.')
        return self


class BendModel(_Strict):
    post_forming_holes: list[PostFormingHole] = Field(default_factory=list,max_length=24)
    enabled: bool = False
    method: Literal['explicit_chain','report_c7b'] = 'explicit_chain'
    source_reference: str = ''
    approved_by: str = ''
    cpk: float = Field(default=1.33, gt=0, le=10)
    samples: int = Field(default=200000, ge=1000, le=200000)
    seed: int = 42
    position_diameter_mm: float = Field(default=0.5, gt=0)
    bend_angle_half_tolerance_deg: float = Field(default=1.0, ge=0, le=10)
    feature_position_half_tolerance_mm: float = Field(default=0.0, ge=0)
    bends: list[BendSpec] = Field(default_factory=list, max_length=24)
    feature_chains: dict[str, list[str]] = Field(default_factory=dict)
    datum_a: str = ''
    datum_b: str = 'locating_hole_B'
    datum_c: str = 'locating_slot_C'
    derive_from_sheet: bool = True
    allow_legacy_feature_chain: bool = False
    datum_alignment: Literal['abc', 'floor'] = 'abc'
    coplanarity_limit_mm: float = Field(default=1.0, gt=0)
    four_foot_centres_mm: list[tuple[float,float,float]] = Field(default_factory=list, max_length=4)
    mating_nut_position_diameter_mm: float | None = Field(default=None, ge=0)
    minimum_fit_probability: float = Field(default=0.9973, gt=0, lt=1)

    @model_validator(mode='after')
    def valid_chains(self):
        ids=[b.id for b in self.bends]
        if len(ids)!=len(set(ids)):
            raise ValueError('Bend IDs must be unique.')
        for tag,chain in self.feature_chains.items():
            if len(chain)!=len(set(chain)) or not set(chain)<=set(ids):
                raise ValueError(f'Feature {tag} must name unique, defined bends in upstream-to-downstream order.')
        if self.four_foot_centres_mm and len(self.four_foot_centres_mm)!=4:
            raise ValueError('Four-foot coplanarity requires exactly four nominal mounting translations.')
        if self.four_foot_centres_mm:
            xy=np.asarray(self.four_foot_centres_mm)[:,:2]
            if np.linalg.matrix_rank(np.column_stack((np.ones(4),xy)))<3:
                raise ValueError('Four-foot positions must define a non-collinear mounting pattern.')
        return self


def sigma_from_cpk(half_tolerance,cpk):
    """Centred normal-process assumption: Cpk = half tolerance / (3 sigma)."""
    if not math.isfinite(half_tolerance) or half_tolerance<0 or not math.isfinite(cpk) or cpk<=0:
        raise ValueError('Half tolerance must be finite/nonnegative and Cpk finite/positive.')
    return half_tolerance/(3*cpk)


def rotate(points,origin,axis,angles):
    """Vectorised Rodrigues rotation; lengths mm, angles radians."""
    points=np.asarray(points,dtype=float)
    axis=np.asarray(axis,dtype=float)
    norm=np.linalg.norm(axis)
    if not np.all(np.isfinite(axis)) or norm<1e-12:
        raise ValueError('Rotation axis must be finite and nonzero.')
    axis=axis/norm
    relative=points-np.asarray(origin,dtype=float)
    cosine=np.cos(angles)[:,None]
    sine=np.sin(angles)[:,None]
    return relative*cosine+np.cross(axis,relative)*sine+np.sum(relative*axis,axis=-1)[:,None]*axis*(1-cosine)+origin


def propagate(point,chain,bends,errors,normal=False):
    count=len(next(iter(errors.values()))) if errors else 1
    points=np.tile(np.asarray(point,dtype=float),(count,1))
    for key in reversed(chain):
        bend=bends[key]
        points=rotate(points,np.zeros(3) if normal else bend.origin_mm,bend.axis,errors[key])
    return points


def interval(successes,n):
    p=successes/n;z=1.96;denom=1+z*z/n
    centre=(p+z*z/(2*n))/denom
    half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denom
    return [max(0.0,centre-half),min(1.0,centre+half)]


def probability_row(values,limit,target):
    values=np.asarray(values,dtype=float)
    passed=values<=limit
    ci=interval(int(np.sum(passed)),len(values))
    return {'status':'PASS' if ci[0]>=target else 'FAIL',
            'pass_probability':float(np.mean(passed)),'confidence_95':ci,
            'samples':len(values),'limit_mm':limit,
            'p95_mm':float(np.quantile(values,.95)), 'p9973_mm':float(np.quantile(values,.9973)),
            'maximum_sample_mm':float(np.max(values))}


def _normalise(vectors,label):
    norm=np.linalg.norm(vectors,axis=-1)
    if np.any(norm<1e-9) or not np.all(np.isfinite(norm)):
        raise ValueError(label+' is degenerate; check datum geometry.')
    return vectors/norm[...,None]


def datum_coordinates(points,a,b,c,a_normal):
    """Primary A plane, B projected to A for origin, projected B-to-C clocking."""
    n=_normalise(np.asarray(a_normal),'Datum A normal')
    direction=np.asarray(c)-b
    x=_normalise(direction-np.sum(direction*n,axis=-1)[...,None]*n,'B/C clocking')
    y=np.cross(n,x)
    origin=np.asarray(b)+np.sum((np.asarray(a)-b)*n,axis=-1)[...,None]*n
    relative=np.asarray(points)-origin
    return np.stack([np.sum(relative*axis,axis=-1) for axis in (x,y,n)],axis=-1)


def derive_geometry(project,artifact,features,cfg):
    """Use declared sheet connectivity, or an explicitly opted-in legacy approximation."""
    from core.sheet import SheetPart
    regions={r.tag:r for r in artifact.tagged_regions}
    coordinates={tag:np.asarray(f['position_mm'],dtype=float) for tag,f in features.items()}
    coordinates.update({tag:np.asarray(r.centroid_mm,dtype=float) for tag,r in regions.items()})
    normals={tag:np.asarray(r.normal,dtype=float) for tag,r in regions.items() if r.normal is not None}
    if cfg.bends:
        chains=dict(cfg.feature_chains)
        return cfg.bends,chains,coordinates,normals,'Explicit engineer-supplied formed-frame hinge geometry.'
    sheet=project.family.sheets.get(artifact.parameters.template_name)
    if sheet is not None and cfg.derive_from_sheet:
        part=SheetPart(sheet,artifact.parameters)
        bends=[]
        for name,bend in part.bends.items():
            bends.append(BendSpec(id=bend.tag,origin_mm=tuple(bend.centre),axis=tuple(bend.child.v),
                                  angle_deg=bend.angle if bend.up else -bend.angle))
        def chain(panel):
            found=[]
            while panel in part.bends:
                found.append(part.bends[panel].tag)
                panel=sheet.panels[panel].joins
            return list(reversed(found))
        chains={item.tag:chain(item.panel) for item in sheet.holes}
        chains.update({tag:chain(item.panel) for tag,item in sheet.faces.items()})
        return bends,chains,coordinates,normals,'Rigid panels and hinge axes derived from the selected sheet feature tree; weld/pressed compliance excluded.'
    if cfg.allow_legacy_feature_chain and artifact.parameters.template_name in {'gusseted_L_sloped','gusseted_L_located'}:
        required={'floor_bend','top_bend'}
        if not required<=features.keys():
            raise ValueError('Legacy approximation needs measured floor_bend and top_bend features.')
        bends=[BendSpec(id=tag,origin_mm=tuple(features[tag]['position_mm']),axis=tuple(features[tag]['axis']),
                        angle_deg=90 if tag=='floor_bend' else -90) for tag in ('floor_bend','top_bend')]
        chains={tag:[] for tag in coordinates}
        for interface in project.interfaces('loaded'):
            chains[interface.region_tag]=['floor_bend','top_bend']
            if interface.clamp_face:chains[interface.clamp_face]=['floor_bend','top_bend']
        return bends,chains,coordinates,normals,'EXPLORATORY legacy rigid-panel approximation from saved bend selectors. Fused side-wall restraint and forming strain are excluded; this does not establish an unfoldable stamping.'
    raise ValueError('No supported sheet bend chain. Supply sourced explicit bends/feature_chains or opt into the labelled legacy approximation.')


def sample_errors(bends,cfg,rng):
    return {b.id:rng.normal(0,math.radians(sigma_from_cpk(
                cfg.bend_angle_half_tolerance_deg if b.half_tolerance_deg is None else b.half_tolerance_deg,cfg.cpk)),cfg.samples)
            for b in bends}


def coplanarity_values(heights,positions):
    """Minimum-zone estimate about the least-squares plane at nominal X/Y locations.

    This is conservative versus a minimum-zone plane optimisation and is explicitly
    identified as such. Position errors are small relative to mounting spacing.
    """
    design=np.column_stack((np.ones(len(positions)),np.asarray(positions)[:,:2]))
    residual=np.asarray(heights)@(np.eye(len(positions))-design@np.linalg.pinv(design))
    return np.ptp(residual,axis=1)


def analyse(project,artifact,features,cfg,stacks=(),run=None):
    if not cfg.enabled:
        return {'status':'NOT_EVALUATED','reason':'Bend-aware tolerance analysis is disabled.'}
    if cfg.method=='report_c7b':
        if run is None:
            raise ValueError('The reported-method adapter requires a source run.')
        return reported_method(run,project,cfg)
    try:
        bend_list,chains,coordinates,normals,method=derive_geometry(project,artifact,features,cfg)
    except ValueError as exc:
        return {'status':'NOT_EVALUATED','reason':str(exc),'open_items':[str(exc)]}
    if not bend_list:
        return {'status':'NOT_EVALUATED','reason':'The selected geometry has no bend chain.'}
    bends={b.id:b for b in bend_list}
    unknown={key for chain in chains.values() for key in chain}-set(bends)
    if unknown:raise ValueError('Undefined bend IDs: '+', '.join(sorted(unknown)))
    a=cfg.datum_a or next((i.clamp_face for i in project.interfaces('loaded') if i.clamp_face),'')
    b,c=cfg.datum_b,cfg.datum_c
    if not {a,b,c}<=coordinates.keys() or a not in normals:
        return {'status':'NOT_EVALUATED','reason':'The A-plane normal and B/C locator coordinates are required.'}
    if any(tag not in chains for tag in (a,b,c)):
        return {'status':'NOT_EVALUATED','reason':'Bend chains must explicitly include all three datums, including empty chains.'}
    rng=np.random.default_rng(cfg.seed)
    errors=sample_errors(bend_list,cfg,rng)
    actual={tag:propagate(point,chains[tag],bends,errors) for tag,point in coordinates.items() if tag in chains}
    normal=propagate(normals[a],chains[a],bends,errors,normal=True)
    rows=[];radials={};missing=[]
    sigma=sigma_from_cpk(cfg.feature_position_half_tolerance_mm,cfg.cpk)
    for interface in project.interfaces('fixed','loaded','datum'):
        tag=interface.region_tag
        if tag not in features or features[tag]['kind'] not in {'bolt_hole','locating_hole','slot'}:continue
        if tag not in actual:
            missing.append(tag);continue
        nominal=datum_coordinates(coordinates[tag],coordinates[a],coordinates[b],coordinates[c],normals[a])
        point=actual[tag]
        if cfg.datum_alignment=='abc':
            moved=datum_coordinates(point,actual[a],actual[b],actual[c],normal)
            delta=moved-nominal
        else:
            delta=point-coordinates[tag]
        if sigma:delta=delta+rng.normal(0,sigma,delta.shape)
        axis=np.asarray(features[tag]['axis'],dtype=float)
        # For the A/B/C datum frame, transform the nominal feature axis to that frame.
        if cfg.datum_alignment=='abc':
            axis=datum_coordinates(coordinates[tag]+axis,coordinates[a],coordinates[b],coordinates[c],normals[a])-nominal
        axis=_normalise(axis,'Feature axis')
        transverse=delta-np.sum(delta*axis,axis=1)[:,None]*axis
        radius=np.linalg.norm(transverse,axis=1)
        radials[tag]=radius
        row=probability_row(2*radius,cfg.position_diameter_mm,cfg.minimum_fit_probability)
        row.update(tag=tag,bends=chains[tag],criterion='Diametrical positional error in the selected datum frame',
                   standard_deviation_xyz_mm=np.std(delta,axis=0).tolist(),
                   process_sigma_feature_mm=sigma)
        rows.append(row)
    cp={'status':'NOT_EVALUATED','reason':'Supply the four reviewed nominal mounting translations to evaluate four-foot coplanarity.'}
    if cfg.four_foot_centres_mm:
        heights=[];positions=[]
        region=next(r for r in artifact.tagged_regions if r.tag==a)
        # Sample each face's selector envelope, conservatively retaining its small margins.
        corners=[(x,y,coordinates[a][2]) for x in (region.bbox_min_mm[0],region.bbox_max_mm[0])
                 for y in (region.bbox_min_mm[1],region.bbox_max_mm[1])]
        for placement in cfg.four_foot_centres_mm:
            foot_errors=sample_errors(bend_list,cfg,rng)
            for corner in corners:
                moved=propagate(corner,chains[a],bends,foot_errors)
                heights.append(moved[:,2]+placement[2])
                positions.append(np.asarray(corner)+placement)
        spread=coplanarity_values(np.array(heights).T,positions)
        cp=probability_row(spread,cfg.coplanarity_limit_mm,cfg.minimum_fit_probability)
        cp['model']='Four independent copies of this foot on a nominal floor; A-face selector-envelope corners, least-squares-plane residual range at nominal X/Y. Weld distortion, floor error, clamp preload and different front/rear geometry excluded.'
    fit={'status':'NOT_EVALUATED','reason':'Supply a floor-hole clearance stack to calculate mating-nut positional capability.'}
    fixed={i.region_tag for i in project.interfaces('fixed')}
    for stack in stacks:
        if stack.tag not in fixed or stack.tag not in radials:continue
        radius=radials[stack.tag]
        clearance=(stack.minimum_hole_diameter_mm-stack.maximum_bolt_diameter_mm)/2
        alpha=1-cfg.minimum_fit_probability
        bracket_bound=float(np.quantile(radius,1-alpha/2))
        rayleigh=math.sqrt(-2*math.log(alpha/2))
        allowable=max(0.0,2*(clearance-bracket_bound)*3*cfg.cpk/rayleigh)
        fit={'status':'PROPOSED','tag':stack.tag,'radial_clearance_mm':clearance,
             'allowable_mating_nut_position_diameter_mm':allowable,
             'bracket_radial_quantile_mm':bracket_bound,
             'method':'Conservative union-bound allocation: half the failure budget to bracket radial error and half to centred normal mating-nut error. Proposed diametrical tolerance requires body-engineer agreement.'}
        if cfg.mating_nut_position_diameter_mm is not None:
            fit['specified_mating_nut_position_diameter_mm']=cfg.mating_nut_position_diameter_mm
            fit['status']='PASS' if clearance>=0 and cfg.mating_nut_position_diameter_mm<=allowable else 'FAIL'
        break
    open_items=[]
    if not cfg.source_reference:open_items.append('Bend tolerances, hinge chain and installation pattern need a source reference.')
    if not cfg.approved_by:open_items.append('An engineer must review the bend/process capability model.')
    if missing:open_items.append('Bend chains missing for mating features: '+', '.join(sorted(missing)))
    if not rows or any(row['status']!='PASS' for row in rows):open_items.append('One or more bend-propagated positional checks are missing or fail.')
    if cp['status']!='PASS':open_items.append('Four-foot coplanarity is unevaluated or does not pass its confidence target.')
    if fit['status']!='PASS':open_items.append('Floor-nut positional capability needs calculation and reviewed mating tolerance.')
    return {'status':'PASS' if not open_items else 'REVIEW_REQUIRED','review_ready':not open_items,
            'samples':cfg.samples,'seed':cfg.seed,'cpk':cfg.cpk,'method':method,
            'distribution':'Centred, independent, untruncated normal bend errors; sigma = symmetric half tolerance / (3*Cpk). Cpk is an input assumption, not a capability measurement.',
            'datum_alignment':cfg.datum_alignment,'datums':{'A':a,'B':b,'C':c},
            'datum_method':'A establishes the primary plane and normal; B projected onto A sets the in-plane origin; projected B-to-C sets clocking.' if cfg.datum_alignment=='abc' else 'Nominal floor-fixed coordinate system; no datum re-registration.',
            'bend_sigmas_deg':{bend.id:sigma_from_cpk(cfg.bend_angle_half_tolerance_deg if bend.half_tolerance_deg is None else bend.half_tolerance_deg,cfg.cpk) for bend in bend_list},
            'bends':[bend.model_dump() for bend in bend_list],'feature_chains':chains,'holes':rows,
            'four_foot_coplanarity':cp,'floor_bolt_fit':fit,'open_items':open_items}


def reported_method(run,project,cfg):
    """Run the author's actual M13 study without changing its published method.

    The canonical module and study are vendored separately with their commit/source
    attribution. This adapter deliberately does not relabel their fixed-frame,
    distance-selected bend approximation as the explicit sheet-tree model above.
    """
    from pathlib import Path
    from core.project import ROOT
    from modules.m13_tolerancing.stack import run as original_run
    from .common import digest
    spec=ROOT/'studies'/f'{project.id}_tolerancing.yaml'
    out=Path(run)/'m13_downstream'/'reported_method'
    original=original_run(Path(run),spec,project=project,out=out,with_drawing=False)
    holes=[{'tag':item['feature'],'status':item['status'],
            'pass_probability':item['share_within_tolerance'],
            'position_diameter_mm':item['position_tolerance_dia_mm'],
            'p99_radial_error_mm':item['radial_error_p99_mm'],
            'bends':item['bends_between'],'bend_tolerance_needed_deg':item['bend_tolerance_needed_deg']}
           for item in original['hole_positions']]
    items=[]
    if any(h['status']!='PASS' for h in holes):items.append('The reported-method bend propagation fails one or more hole-position checks.')
    if not cfg.source_reference:items.append('Review the canonical study sources and record the review reference.')
    if not cfg.approved_by:items.append('Engineer review of the reported-method assumptions is pending.')
    cp=original.get('coplanarity') or {'status':'NOT_EVALUATED'}
    if cp['status']!='PASS':items.append('Reported-method four-foot height spread is unevaluated or fails.')
    fit=original['floor_fastener']
    return {'status':'REVIEW_REQUIRED' if items else 'PASS','review_ready':not items,
            'method':'Author M13 study, preserved: fixed nominal B/C/A frame; bends selected by distance from B; independent centred errors. This is a screening approximation, not fixture re-registration.',
            'source':'source-reference-omitted',
            'study_file':spec.relative_to(ROOT).as_posix(),'study_sha256':digest(spec),
            'samples':original['method']['samples'],'seed':original['method']['seed'],
            'capability':original['method']['capability'],
            'holes':holes,'four_foot_coplanarity':cp,'floor_bolt_fit':fit,
            'gdt':original['gdt'],'basic_dimensions':original['basic_dimensions'],
            'open_items':items,'original_report':out.relative_to(run).as_posix()+'/m13_report.json',
            'notes':['The canonical study uses ±4 sigma as a rounded interpretation of Cpk 1.33.',
                     'Coplanarity is a four-foot height range from bend scatter, excluding floor/thickness variation.',
                     'Floor-nut position budget is derived from fixed-fastener arithmetic and requires body-engineer agreement.',
                     'The study own sample count/seed supersede the generic bend-model fields.']}
