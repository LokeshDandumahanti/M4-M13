from __future__ import annotations

import math
import shutil
from pathlib import Path

import numpy as np

from .common import digest, folder, gate_current, read, report, save_report, source, write, now


def monte_carlo(features, cfg):
    rng = np.random.default_rng(cfg.seed)
    n = cfg.samples
    shared = rng.normal(0,cfg.bracket_datum_sigma_mm,(n,3))-rng.normal(0,cfg.mate_datum_sigma_mm,(n,3))
    rotation = rng.normal(0,math.radians(cfg.relative_rotation_sigma_deg),(n,3))
    jointly = np.ones(n,dtype=bool)
    rows = []
    for stack in cfg.stacks:
        if stack.tag not in features or features[stack.tag]['kind'] not in {'bolt_hole','locating_hole','slot'}:
            raise ValueError('Tolerance stack must name a CAD hole or slot: '+stack.tag)
        feature = features[stack.tag]
        if stack.minimum_hole_diameter_mm > feature['size_mm']:
            raise ValueError('Minimum hole diameter exceeds nominal CAD size: '+stack.tag)
        axis = np.asarray(feature['axis'],dtype=float)
        if not np.all(np.isfinite(axis)) or np.linalg.norm(axis)<1e-9:
            raise ValueError('CAD feature axis is invalid: '+stack.tag)
        axis /= np.linalg.norm(axis)
        centre = np.asarray(feature['position_mm'],dtype=float)
        offset = centre-np.asarray(stack.mate_centre_mm)
        independent = rng.normal(0,math.hypot(stack.bracket_sigma_mm,stack.mate_sigma_mm),(n,3))
        error = independent + shared + np.cross(rotation,centre) + offset
        transverse = error - (error@axis)[:,None]*axis
        radial = np.linalg.norm(transverse,axis=1)
        fit_error = radial
        if feature['kind']=='slot':
            if stack.slot_axis is None or stack.minimum_slot_length_mm is None:
                raise ValueError('Slot fit needs sourced overall length and in-plane slot_axis: '+stack.tag)
            along = np.asarray(stack.slot_axis,dtype=float)
            along /= np.linalg.norm(along)
            if abs(np.dot(along,axis))>1e-6:
                raise ValueError('Slot axis must lie in the hole plane: '+stack.tag)
            longitudinal = transverse@along
            perpendicular = np.linalg.norm(transverse-longitudinal[:,None]*along,axis=1)
            half_segment=(stack.minimum_slot_length_mm-stack.minimum_hole_diameter_mm)/2
            fit_error=np.sqrt(perpendicular**2+np.maximum(np.abs(longitudinal)-half_segment,0)**2)
        elif stack.slot_axis is not None:
            raise ValueError('Slot inputs were supplied for a round hole: '+stack.tag)
        clearance = (stack.minimum_hole_diameter_mm-stack.maximum_bolt_diameter_mm)/2
        passing = fit_error<=clearance
        jointly &= passing
        rows.append({'tag':stack.tag,'available_radial_clearance_mm':clearance,
                     'nominal_radial_offset_mm':float(np.linalg.norm(offset-np.dot(offset,axis)*axis)),
                     'p95_radial_error_mm':float(np.quantile(radial,.95)),
                     'p9973_radial_error_mm':float(np.quantile(radial,.9973)),
                     'pass_probability':float(np.mean(passing)), 'source':stack.reference})
    if not rows:
        return {'status':'NOT_EVALUATED','reason':'Supply mating hole coordinates, measured process scatter and hole/bolt limits.','holes':[]}
    p = float(np.mean(jointly))
    z = 1.96
    denominator = 1+z*z/n
    centre = (p+z*z/(2*n))/denominator
    half = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denominator
    return {'status':'PASS' if centre-half>=cfg.minimum_assembly_probability else 'FAIL', 'samples':n,'seed':cfg.seed,
            'assembly_pass_probability':p,'confidence_95':[max(0,centre-half),min(1,centre+half)],
            'target_probability':cfg.minimum_assembly_probability,'holes':rows,
            'model':'Round-hole radial clearance and capsule-slot clearance at fixed assembled datums; independent normal feature scatter, shared datum translations and small 3-axis pattern rotations. Slot length/orientation use the cited mating drawing. Form error, compliance and assembly float are excluded.'}


def cad_views(step):
    from build123d import import_step
    solid = import_step(step)
    output = []
    # OpenCascade hidden-line removal, orthographic; all dimensions remain in mm.
    for name,viewpoint,up in [('Front',(0,-1000,0),(0,0,1)),('Top',(0,0,1000),(0,1,0)),('Right',(1000,0,0),(0,0,1))]:
        view = solid.drawing_view(viewpoint,up=up,look_at=(0,0,0))
        visible,hidden = view
        groups = []
        for edges in (visible,hidden):
            paths = []
            for edge in edges:
                count = 2 if str(edge.geom_type).endswith('LINE') else 49
                paths.append([(float(p.X),float(p.Y)) for p in [edge.position_at(float(t)) for t in np.linspace(0,1,count)]])
            groups.append(paths)
        output.append({'name':name,'visible':groups[0],'hidden':groups[1]})
    return output


def render_exports(target, artifact, cfg, dimensions, datums, specials, stack, released=None):
    import ezdxf
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.lib.utils import simpleSplit
    views = cad_views(artifact.step_path)
    stem = 'drawing_released' if released else 'drawing_draft'
    doc = ezdxf.new('R2010')
    doc.units=4
    for name,color in [('VISIBLE',7),('HIDDEN',8),('DIMENSIONS',2),('NOTES',3)]:
        doc.layers.new(name,dxfattribs={'color':color})
    model = doc.modelspace()
    width,height = landscape(A3)
    register=[
        'Source feature coordinates use the STEP global frame; the engineer confirms datum alignment.',
        'Feature position tolerance is diametrical; Monte Carlo inputs are measured per-axis standard deviations.',
        'The stack model excludes joint compliance, form error and assembly float. It does not establish regulatory acceptance.',
        '', 'NAMED CAD PARAMETERS']
    register += [f'{key}: {value:g} '+('deg' if key.endswith('_deg') else 'mm') for key,value in artifact.parameters.model_dump().items()
                 if isinstance(value,(int,float)) and not isinstance(value,bool)]
    register += ['', 'FEATURE DIMENSIONS - all units mm']
    register += [f"{item['tag']} | {item['kind']} | size {item['size_mm']:.3f} | centre "+', '.join(f'{v:.3f}' for v in item['position_mm']) for item in dimensions]
    register += ['', 'DATUMS AND CONTROLS', *[key+' = '+value for key,value in datums.items()],
                 'Position control: '+(f'DIA {cfg.position_tolerance_mm:g} mm | A | B | C' if cfg.position_tolerance_mm else 'PENDING'),
                 'General tolerance: '+(f'+/- {cfg.general_tolerance_mm:g} mm' if cfg.general_tolerance_mm else 'PENDING'),
                 'Material: '+(cfg.material or 'PENDING'), 'Coating: '+(cfg.coating or 'PENDING'),
                 'Mating interfaces: '+(cfg.interface_reference or 'PENDING'),
                 'Process capability: '+(cfg.capability_reference or 'PENDING'),
                 'Datum reference: '+(cfg.datum_reference or 'PENDING'),
                 'Tolerance source: '+(cfg.tolerance_reference or 'PENDING'), '', 'SPECIAL CHARACTERISTICS']
    register += [f"{item.get('item_id','')} [{item.get('special_characteristic')}] {item.get('failure_mode','')} | requirements: "+', '.join(item.get('function_and_req_ids',[])) for item in specials]
    register += ['', 'MONTE CARLO STACK-UP', stack.get('model',stack.get('reason',''))]
    if stack.get('confidence_95'):
        register += [f"Joint fit probability {stack['assembly_pass_probability']:.6f}; 95% confidence interval {stack['confidence_95']}; target {stack['target_probability']}; N={stack['samples']}; seed={stack['seed']}."]
    register += [f"{item['tag']}: P(fit)={item['pass_probability']:.5f}; radial clearance={item['available_radial_clearance_mm']:.3f} mm; P99.73 radial error={item['p9973_radial_error_mm']:.3f} mm. Source: {item['source']}" for item in stack.get('holes',[])]
    bend=stack.get('bend_aware',{})
    if bend and bend.get('status')!='NOT_EVALUATED':
        register += ['', 'BEND-AWARE POSITION AND COPLANARITY', bend.get('method',''),
                     f"Samples {bend.get('samples')}; seed {bend.get('seed')}; capability {bend.get('capability',bend.get('cpk'))}"]
        register += [f"{item['tag']}: {item['status']}; probability within position tolerance {item.get('pass_probability')}; bends {', '.join(item.get('bends',[]))}" for item in bend.get('holes',[])]
        register += ['Four-foot result: '+str(bend.get('four_foot_coplanarity',{})),
                     'Floor fastener fit: '+str(bend.get('floor_bolt_fit',{})),
                     *bend.get('notes',[])]
    register_lines=[line for value in register for line in (simpleSplit(value,'Helvetica',10,width-90) or [''])]
    chunks=[]
    cursor=0
    while cursor<len(register_lines):
        end=min(cursor+43,len(register_lines))
        if end<len(register_lines):
            while end>cursor+1 and (not register_lines[end-1].strip() or register_lines[end-1].isupper()):end-=1
        chunks.append(register_lines[cursor:end])
        cursor=end
    total_pages=1+len(chunks)
    pdf = canvas.Canvas(str(target/(stem+'.pdf')),pagesize=(width,height))
    pdf.setTitle(cfg.number+' - '+artifact.parameters.concept_id)
    pdf.setAuthor('VAIPER engineering workbench')
    def text(x,y,value,size=9):
        pdf.setFont('Helvetica',size)
        pdf.drawString(x,y,str(value).encode('latin-1','replace').decode('latin-1'))
    def summary(x,y,value,size=9):
        lines=simpleSplit(str(value),'Helvetica',size,490)
        for index,line in enumerate(lines[:2]):
            text(x,y-index*(size+1),line+(' (see register)' if index==1 and len(lines)>2 else ''),size)
    state = 'ENGINEER RELEASED' if released else 'DRAFT - NOT FOR MANUFACTURE'
    pdf.rect(22,22,width-44,height-44)
    text(40,height-50,cfg.number+'  Rev '+cfg.revision,18)
    text(40,height-72,state,12)
    text(40,height-89,'Orthographic views from source STEP; all dimensions in mm. Do not scale print.',9)
    boxes = [(45,410,510,280),(45,105,510,280),(595,410,520,280)]
    for i,(view,box) in enumerate(zip(views,boxes)):
        x,y,w,h = box
        paths = view['visible']+view['hidden']
        pts = [p for line in paths for p in line]
        if not pts: raise ValueError('CAD projection has no edges.')
        lo = np.min(pts,axis=0); hi=np.max(pts,axis=0)
        size = np.maximum(hi-lo,1)
        scale=min((w-80)/size[0],(h-75)/size[1])
        origin=np.array([x+(w-size[0]*scale)/2,y+45+(h-75-size[1]*scale)/2])-lo*scale
        pdf.setStrokeColorRGB(.80,.83,.85); pdf.rect(x,y,w,h)
        text(x+12,y+h-20,view['name']+'   View scale '+f'{scale/ (72/25.4):.3f}:1',10)
        for hidden,lines in [(True,view['hidden']),(False,view['visible'])]:
            pdf.setDash(3,2) if hidden else pdf.setDash()
            pdf.setLineWidth(.35 if hidden else .7)
            pdf.setStrokeColorRGB(.65,.65,.65) if hidden else pdf.setStrokeColorRGB(.08,.13,.17)
            for points in lines:
                p=pdf.beginPath(); p.moveTo(*(np.array(points[0])*scale+origin))
                for point in points[1:]: p.lineTo(*(np.array(point)*scale+origin))
                pdf.drawPath(p)
                model.add_lwpolyline([(a+i*180,b) for a,b in points],dxfattribs={'layer':'HIDDEN' if hidden else 'VISIBLE'})
        pdf.setDash(); pdf.setStrokeColorRGB(.15,.15,.15)
        left,bottom=lo*scale+origin; right,top=hi*scale+origin
        pdf.line(left,bottom-15,right,bottom-15)
        for end in (left,right): pdf.line(end,bottom-19,end,bottom-10)
        text((left+right)/2-18,bottom-28,f'{size[0]:.2f} REF',8)
        pdf.line(right+15,bottom,right+15,top)
        text(right+18,(bottom+top)/2,f'{size[1]:.2f}',8)
        model.add_text(view['name'],dxfattribs={'height':4,'layer':'NOTES','insert':(i*180,-25)})
    summary(610,365,'Material: '+(cfg.material or 'PENDING'),10)
    summary(610,340,'Coating: '+(cfg.coating or 'PENDING'),10)
    text(610,325,'Thickness: '+f'{artifact.parameters.thickness_mm:g} mm (nominal)',10)
    text(610,305,'Mass: '+f'{artifact.mass_g:.2f} g (CAD solid)',10)
    text(610,285,'General tolerance: '+(f'+/- {cfg.general_tolerance_mm:g} mm' if cfg.general_tolerance_mm else 'PENDING'),10)
    summary(610,265,'Datum proposal: '+', '.join(f'{k}: {v}' for k,v in datums.items()),9)
    text(610,245,'Position control: '+(f'diametrical {cfg.position_tolerance_mm:g} mm | '+ '|'.join(datums) if cfg.position_tolerance_mm else 'PENDING'),9)
    text(610,225,'GD&T is a proposal until the datum and tolerance references are reviewed.',8)
    text(610,205,'Special characteristics: '+str(len(specials))+' linked DFMEA rows; see sheet 2.',9)
    text(610,185,'Stack-up: '+stack['status']+'; detailed assumptions on sheet 2.',9)
    if released:
        text(610,155,'Released by '+released['engineer'],10)
        text(610,137,'Review '+released['reference'],9)
    text(40,53,artifact.parameters.concept_id+' | STEP SHA-256 '+digest(artifact.step_path)[:24],8)
    text(width-100,53,f'Sheet 1 / {total_pages}',8)
    pdf.showPage()
    for index,item in enumerate(dimensions):
        model.add_text(f"{item['tag']} size {item['size_mm']:.3f} mm XYZ "+str(item['position_mm']),dxfattribs={'height':2.5,'layer':'DIMENSIONS','insert':(0,-40-5*index)})
    for page_index,lines in enumerate(chunks):
        pdf.rect(22,22,width-44,height-44)
        text(40,height-48,'Dimension, datum and special-characteristic register',17)
        text(40,height-70,state+' | '+cfg.number+' Rev '+cfg.revision,10)
        for index,line in enumerate(lines):text(40,height-105-index*15,line,10)
        text(40,53,'Source STEP SHA-256 '+digest(artifact.step_path),8)
        text(width-100,53,f'Sheet {page_index+2} / {total_pages}',8)
        if page_index<len(chunks)-1:pdf.showPage()
    model.add_text(state,dxfattribs={'height':5,'layer':'NOTES','insert':(0,-110)})
    pdf.save()
    doc.saveas(target/(stem+'.dxf'))
    return [target/(stem+'.pdf'),target/(stem+'.dxf')]


def generate(run,settings):
    project,artifact=source(run)
    cfg=settings.drawing
    target=folder(run,'M13');target.mkdir(parents=True,exist_ok=True)
    features=read(run/'m4_concepts'/f'{artifact.parameters.concept_id}_features.json',{}).get('features',[])
    by_tag={f['tag']:f for f in features}
    datums=cfg.datums or {'A':next((i.clamp_face for i in project.interfaces('loaded') if i.clamp_face),'mounting face'),
                          'B':'locating_hole_B','C':'locating_slot_C'}
    stack=monte_carlo(by_tag,cfg)
    bend_cfg=getattr(cfg,'bend_model',None)
    if bend_cfg is not None and bend_cfg.enabled:
        from .tolerance_chain import analyse
        stack['bend_aware']=analyse(project,artifact,by_tag,bend_cfg,cfg.stacks,run=run)
        from .post_forming import apply_post_forming
        apply_post_forming(stack['bend_aware'],bend_cfg)
    open_items=[]
    if stack.get('bend_aware'):
        open_items.extend(stack['bend_aware'].get('open_items',[]))
        if stack['bend_aware'].get('status')=='NOT_EVALUATED':
            open_items.append('Bend-aware analysis is incomplete: '+stack['bend_aware'].get('reason','unknown geometry'))
    required_round={i.region_tag for i in project.interfaces('fixed','loaded','datum')
                    if i.region_tag in by_tag and by_tag[i.region_tag]['kind'] in {'bolt_hole','locating_hole','slot'}}
    supplied={s.tag for s in cfg.stacks}
    if missing:=required_round-supplied:
        open_items.append('Tolerance stack is missing mating features: '+', '.join(sorted(missing)))
    for field in ('material','coating','interface_reference','capability_reference','datum_reference','tolerance_reference'):
        if not getattr(cfg,field):open_items.append('Drawing input missing: '+field)
    if set(datums)!={'A','B','C'}:open_items.append('Review the three-datum reference frame A/B/C.')
    regions={r.tag for r in artifact.tagged_regions}
    if not set(datums.values())<=regions:open_items.append('One or more proposed datums have no matching CAD tagged region.')
    if cfg.general_tolerance_mm is None or cfg.position_tolerance_mm is None:open_items.append('Approved general and position tolerances are required.')
    if stack['status']!='PASS':open_items.append('Round-hole Monte Carlo assembly fit is missing or below its confidence target.')
    if not gate_current(run,'M11'):open_items.append('M11 manufacturability review is missing or stale.')
    if not gate_current(run,'M12'):open_items.append('M12 assembly review is missing or stale.')
    if project.family.template(artifact.parameters.template_name).draft_layout and not cfg.interface_reference:
        open_items.append('Locator positions remain provisional until confirmed by the mating drawing.')
    if settings.approved_parameter_changes:open_items.append('Apply corrected CAD in a new source run before drawing release.')
    dfmea_files=list((run/'m6_dfmea').glob('*_dfmea.json'))
    raw=read(dfmea_files[0],[]) if dfmea_files else []
    rows=raw if isinstance(raw,list) else raw.get('rows',[])
    specials=[r for r in rows if r.get('special_characteristic') not in (None,'None')]
    files=render_exports(target,artifact,cfg,features,datums,specials,stack)
    shutil.copyfile(artifact.step_path,target/'drawing_source.step');files.append(target/'drawing_source.step')
    write(target/'tolerance_stack.json',stack);files.append(target/'tolerance_stack.json')
    if stack.get('bend_aware'):
        write(target/'bend_aware_tolerance.json',stack['bend_aware']);files.append(target/'bend_aware_tolerance.json')
        files += [p for p in (target/'reported_method').rglob('*') if p.is_file()]
    dependencies=[folder(run,s)/'report.json' for s in ('M11','M12')]+[folder(run,s)/'review.json' for s in ('M11','M12')]
    return save_report(run,'M13',settings,{'status':'DRAFT','review_ready':not open_items,'open_items':open_items,
        'datums':datums,'dimensions':features,'special_characteristics':specials,'tolerance_stack':stack,
        'bend_aware':stack.get('bend_aware')},files,dependencies)


def release(run,engineer,reference):
    from .contracts import Settings
    if not engineer.strip() or not reference.strip():raise ValueError('Release needs an engineer and release reference.')
    for stage in ('M11','M12','M13'):
        if not gate_current(run,stage):raise ValueError(stage+' needs a current approved review before drawing release.')
    value=report(run,'M13');settings=Settings.model_validate(value['settings'])
    _,artifact=source(run)
    target=folder(run,'M13')
    stamp={'engineer':engineer.strip(),'reference':reference.strip(),'at':now()}
    files=render_exports(target,artifact,settings.drawing,value['dimensions'],value['datums'],
                         value['special_characteristics'],value['tolerance_stack'],released=stamp)
    manifest={**stamp,'source_report_sha256':digest(target/'report.json'),
              'reviews':{s:digest(folder(run,s)/'review.json') for s in ('M11','M12','M13')},
              'files':{p.name:digest(p) for p in files},'note':'Drawing release; physical prototype validation and overall design sign-off are separate.'}
    write(target/'release.json',manifest)
    return manifest
