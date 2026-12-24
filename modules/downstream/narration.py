"""Adapt computed downstream reports to upstream's checked local-AI text layer.

The model is only a narrator; its response never changes calculations or gates.
"""
from __future__ import annotations


def facts_of(stage,data):
    facts=[]
    if stage=='M9':
        for case in data.get('cases',[]):
            facts.append(f"{case['dvp_id']}: solver {case['solver_status']}; acceptance {case['acceptance_outcome']}; engineering validity {case['engineering_validity']}.")
    elif stage=='M10':
        selected=data.get('suggested_trial')
        facts.append(f"Study: {len(data.get('trials',[]))} evaluated trials.")
        facts.append(f"Suggested CAD mass: {selected['mass_g']} g." if selected else 'Suggested candidate: none.')
        facts.append('Full FEA confirmation: '+('completed' if (data.get('confirmation') or {}).get('all_numeric_checks_pass') else 'pending or incomplete')+'.')
        facts.append('Screening selection is not a released design.')
    elif stage=='M11':
        rules=data.get('rules',[])
        facts.append(f"Forming rules: {sum(r['status']=='PASS' for r in rules)} pass; {sum(r['status']=='FAIL' for r in rules)} fail.")
        facts.append('Flat pattern: '+('calculated draft' if data.get('flat') else 'uncalibrated range or unavailable')+'.')
        for bend in data.get('bend_allowances',[])[:2]:
            if bend.get('overbend_deg') is not None:facts.append(f"{bend.get('tag',bend.get('bend','Bend'))}: overbend {bend['overbend_deg']} degrees.")
    elif stage=='M12':
        for item in data.get('tool_access',[]):facts.append(f"Tool access at {item['interface']}: {item['status']}.")
        facts.append('Mistake-proofing: '+data.get('orientation',{}).get('status','NOT_EVALUATED')+'.')
    elif stage=='M13':
        stack=data.get('tolerance_stack',{})
        facts.append('Tolerance fit: '+stack.get('status','NOT_EVALUATED')+'.')
        for hole in stack.get('holes',[])[:3]:facts.append(f"{hole['tag']}: fit probability {hole['pass_probability']}.")
        facts.append('Drawing status: DRAFT; engineer review is required.')
    facts.append(f"Open items: {len(data.get('open_items',[]))}.")
    return facts


def explain(run,stage,data,settings):
    facts=facts_of(stage,data);fallback=' '.join(facts)
    cfg=settings.narration
    if not cfg.enabled:return {'source':'rules','text':fallback,'reason':'Local model narration is disabled.','checked':True,'facts':facts}
    from core.project import run_project
    from modules.ai_layer import draft
    try:
        result=draft('Summarise the computed results in two short sentences, preserving pending and failed checks.',
                     facts,fallback,module=stage,step='downstream_summary',run=run,project=run_project(run),
                     timeout_s=cfg.timeout_s,model=cfg.model)
    except Exception as error:
        result={'source':'rules','text':fallback,'checked':True,'model':cfg.model,
                'reason':'Local narration could not be produced: '+str(error)}
    return {**result,'facts':facts,'scope':'Text proposal only; calculations, acceptance and approval stay with the engine and engineer.'}
