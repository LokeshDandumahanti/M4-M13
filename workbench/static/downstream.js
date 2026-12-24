'use strict';

(() => {
  let instanceNumber = 0;
  let fragmentPromise;
  function createReviewPanel({onError, standalone=false, container:initialContainer=null}={}) {
  const instanceId = 'downstream-review-'+(++instanceNumber);
  let root = standalone ? (initialContainer || document) : null;
  let host = initialContainer;
  let active = standalone;
  let destroyed = false;
  let bound = false;
  let timer = null;
  const listeners = [];
  const $ = id => standalone ? root?.getElementById(id) : root?.querySelector('[data-review-id="'+id+'"]');
  function listen(node, type, handler) { if(!node)return;node.addEventListener(type,handler);listeners.push(()=>node.removeEventListener(type,handler)); }
  function current(epoch,selectedRun=run,selectedStage=stage) { return !destroyed&&active&&epoch===generation&&selectedRun===run&&selectedStage===stage; }
  function draftKey() { return run+'\u0000'+stage; }
  function remember() {
    if(!active||!root||!settings)return;
    if(!advancedDirty){try{collectSettings();}catch{ /* Keep invalid form text in the context draft. */ }}
    drafts.set(draftKey(),{settings:clone(settings),dirty,advancedDirty,fullSettingsDirty,
      json:$('settings-json').value,
      controls:Array.from($('settings-fields').querySelectorAll('[data-path]'),control=>({path:control.dataset.path,value:control.value,checked:control.checked})),
      engineer:$('review-engineer').value,reference:$('review-reference').value,notes:$('review-notes').value,
      solve:$('solve-all').checked,advancedOpen:$('advanced-settings').open});
  }
  function restoreDraft(draft) {
    if(!draft)return;
    if(draft.dirty)for(const saved of draft.controls||[]){const control=Array.from($('settings-fields').querySelectorAll('[data-path]')).find(item=>item.dataset.path===saved.path);if(control){control.value=saved.value;if(control.type==='checkbox')control.checked=saved.checked;}}
    if(draft.advancedDirty)$('settings-json').value=draft.json;
    $('review-engineer').value=draft.engineer||'';$('review-reference').value=draft.reference||'';$('review-notes').value=draft.notes||'';
    $('solve-all').checked=!!draft.solve;$('advanced-settings').open=!!draft.advancedOpen;
  }

  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const pretty = value => JSON.stringify(value, null, 2);
  const clone = value => JSON.parse(JSON.stringify(value));
  const stages = {
    M9: {short:'CAE assessment', title:'CAE results and requirement evidence', description:'Read the saved solver evidence, compare numerical results with the DVP criteria, and keep engineering validity visible.', intro:'Assess the saved evidence, or explicitly solve the planned cases first. Missing output stays unevaluated.'},
    M10: {short:'Optimisation', title:'Explore the design trade-off', description:'Run a repeatable parameter study, validate its surrogate on held-out folds, and check nominal and manufacturing-gauge endpoints.', intro:'New studies default to 40 samples and five-fold validation. Choose the PDF C7b profile or custom bounds. Structural endpoint studies and full confirmation can take time.'},
    M11: {short:'Sheet-metal DfM', title:'Prepare a manufacturable sheet-metal design', description:'Check every measured feature, develop calibrated or low/high K-factor flats, calculate springback and search for verified parameter fixes.', intro:'Choose the attributed PDF springback formula, an elastic-plastic strip estimate, or a measured shop allowance. Calculated values and uncalibrated flat ranges remain provisional.'},
    M12: {short:'Assembly & joining', title:'Review assembly and joining', description:'Check fasteners, welds and tool envelopes, then test whether reversed or mirrored locating patterns can fit the nominal pins.', intro:'Mating STEP paths are relative to the source run. Supply pin and slot data for a complete orientation check; a permitted common left/right part needs its own reviewed reference.'},
    M13: {short:'Drawing & tolerance', title:'Prepare the drawing release', description:'Generate drawing views, hole/slot fit and optional bend-aware capability and four-foot coplanarity studies, then review the package.', intro:'Supply reviewed datum, interface and capability sources. The bend model can replay the PDF study or use an explicit rigid-panel chain. Draft drawings stay marked until their release gates clear.'}
  };
  let stage = 'M9';
  let run = '';
  let data = null;
  let settings = null;
  let dirty = false;
  let advancedDirty = false;
  let busy = false;
  let loadingGeneration = null;
  let fullSettingsDirty = false;
  let editVersion = 0;
  let generation = 0;
  const drafts = new Map();
  const definitions = {
    M9: [],
    M10: [
      ['optimisation.study_profile','Study profile','select','custom|report_c7b'],
      ['optimisation.variables','Custom parameter bounds','json','Used by the custom profile. Empty object uses a thickness/width study. Example: {"thickness_mm":{"low":2.9,"high":3.2}}. The PDF profile reads its attributed study bounds.'],
      ['optimisation.samples','DOE samples','integer','New-study default 40; allowed 4–128. Use enough samples for the selected variable count and validation folds.'],
      ['optimisation.validation_folds','Held-out validation folds','integer','Default five folds; allowed 2–10. The report records actual folds and response error.'],
      ['optimisation.robust_endpoints','Check manufacturing-gauge endpoints','boolean','Enforces nominal/minimum-gauge forming and structure, plus maximum-gauge CAD mass. Maximum-gauge DfM deviations remain visible.'],
      ['optimisation.sheet_thickness_tolerance_mm','Sheet-thickness half tolerance (mm)','number','Nominal minus/plus this value. The default 0.35 mm is the study assumption; confirm the applicable material tolerance.'],
      ['optimisation.objective','Objective','select','mass|cost'],
      ['optimisation.seed','Random seed','integer'],
      ['optimisation.structural','Run structural screening','boolean','Clearing this runs a CAD-only study and does not establish feasibility.'],
      ['optimisation.confirm_full_fea','Confirm the suggested design with all FEA cases','boolean','Creates a linked run. Full cases may generate large files.'],
      ['optimisation.thickness_sigma_mm','Thickness scatter σ (mm)','number','Measured standard deviation.'],
      ['optimisation.yield_sigma_MPa','Yield-strength scatter σ (MPa)','number','Measured standard deviation.'],
      ['optimisation.robustness_samples','Robustness samples','integer'],
      ['optimisation.material_cost_per_kg','Material cost / kg','number'],
      ['optimisation.conversion_cost_per_part','Conversion cost / part','number'],
      ['optimisation.cost_reference','Cost source reference','text']
    ],
    M11: [
      ['shop.reference','Shop capability reference','text'],
      ['shop.k_factor','Calibrated K-factor','number','Greater than zero and at most 0.5.'],
      ['shop.stock_sheet_mm','Stocked sheet [length, width] (mm)','json','Use [2500, 1250], for example, only when supported by the shop input; null leaves it open.'],
      ['shop.springback_deg','Measured springback allowance (deg)','number'],
      ['shop.springback_method','Springback method','select','report_gardiner|elastic_plastic|measured'],
      ['shop.springback_reference','Springback model / bend-trial review reference','text','Calculated models use stated material values. Production tool angles still need shop calibration.'],
      ['shop.fix_search_enabled','Search parameter corrections with regenerated CAD','boolean','Proposes bounded changes that clear DfM checks without adding new failures. It does not apply an engineering change.'],
      ['shop.fix_search_budget','CAD fix-search evaluation budget','integer','Maximum candidate rebuilds, 1–80. No verified correction within the budget remains an engineer action.'],
      ['shop.formability_reference','Formability / process reference','text'],
      ['shop.process_deviation_reference','Approved process deviation reference','text','Required where welded sheet plates depart from the specified production route.']
    ],
    M12: [
      ['assembly.reference','Assembly-line and interface reference','text'],
      ['assembly.mistake_proofing_reference','Mistake-proofing review reference','text'],
      ['assembly.orientation_checks','Test reversed and mirrored locating patterns','boolean'],
      ['assembly.locating_pin_diameter_mm','Locating pin diameter (mm)','number','Use the reviewed mating pin diameter. Missing diameter uses an explicitly labelled nominal CAD screen.'],
      ['assembly.locating_pin_reference','Locating pin / mating-pattern source','text'],
      ['assembly.slot_lengths_mm','Slot overall lengths by feature tag (mm)','json','For example {"locating_slot_C":10}; enter only dimensions supported by the mating drawing.'],
      ['assembly.slot_axes','Slot in-plane directions by feature tag','json','Map a slot tag to its [x,y,z] direction in the saved CAD frame.'],
      ['assembly.same_part_left_right','Left and right intentionally use the same part','boolean','This permits a mirror fit only when an interchangeability reference is also supplied.'],
      ['assembly.interchangeability_reference','Common left/right part approval reference','text'],
      ['assembly.mating_parts','Aligned mating STEP parts','json','Array of {"file":"assembly/floor.step","reference":"approved CAD revision"}. Paths are relative to the source run.'],
      ['assembly.fasteners','Fasteners by CAD feature tag','json','Each tag needs reference, tool_radius_mm, tool_reach_mm, approach (1 or -1), torque_Nm and weld_reference where applicable.']
    ],
    M13: [
      ['drawing.number','Drawing number','text'], ['drawing.revision','Revision','text'],
      ['drawing.material','Material note','text'], ['drawing.coating','Coating note','text'],
      ['drawing.interface_reference','Approved interface source','text'],
      ['drawing.capability_reference','Process capability source','text'],
      ['drawing.datum_reference','Datum review reference','text'],
      ['drawing.datums','Datum register','json','Map A, B and C to matching CAD region tags. An empty object generates a proposal.'],
      ['drawing.general_tolerance_mm','General tolerance ± (mm)','number'],
      ['drawing.position_tolerance_mm','Diametrical position tolerance (mm)','number'],
      ['drawing.tolerance_reference','Tolerance source reference','text'],
      ['drawing.stacks','Hole and slot tolerance stacks','json','Each entry: tag, mate_centre_mm [x,y,z], bracket_sigma_mm, mate_sigma_mm, minimum_hole_diameter_mm (or slot width), maximum_bolt_diameter_mm, reference. Slots also need minimum_slot_length_mm and slot_axis [x,y,z].'],
      ['drawing.samples','Monte Carlo samples','integer','1,000–200,000.'],
      ['drawing.seed','Random seed','integer'],
      ['drawing.minimum_assembly_probability','Minimum assembly probability','number','Default 0.9973. The lower 95% confidence bound must meet this target.'],
      ['drawing.bracket_datum_sigma_mm','Bracket datum scatter σ (mm)','number'],
      ['drawing.mate_datum_sigma_mm','Mating datum scatter σ (mm)','number'],
      ['drawing.relative_rotation_sigma_deg','Relative pattern rotation scatter σ (deg)','number'],
      ['drawing.bend_model','Bend-aware capability model','json','Set enabled:true and method:"report_c7b" for the attributed PDF study (200,000 parts), or method:"explicit_chain" for declared hinges/sheet-tree geometry. The full model includes cpk, samples, bend tolerances, datum alignment, four_foot_centres_mm and source/engineer references. Leave approvals blank until reviewed.']
    ]
  };
  const narrationFields=[
    ['narration.enabled','Use checked local-model explanations','boolean','The model narrates computed facts only. Rejected or unavailable narration falls back to deterministic text.'],
    ['narration.model','Local narration model','text','Ollama model name already installed on this PC. No model output changes a result, criterion or approval.'],
    ['narration.timeout_s','Narration timeout (seconds)','number','The report records the text source, factual-check result and any fallback reason.']
  ];
  const optionLabels={mass:'Lowest CAD mass',cost:'Lowest estimated cost',custom:'Custom parameter bounds',report_c7b:'PDF C7b study',report_gardiner:'PDF-compatible radius formula',elastic_plastic:'Elastic-plastic strip estimate',measured:'Measured shop allowance'};
  const inputDefaults={
    'optimisation.study_profile':'custom','optimisation.validation_folds':5,'optimisation.robust_endpoints':true,'optimisation.sheet_thickness_tolerance_mm':0.35,
    'shop.springback_method':'report_gardiner','shop.springback_reference':'','shop.fix_search_enabled':true,'shop.fix_search_budget':24,
    'assembly.orientation_checks':true,'assembly.locating_pin_diameter_mm':null,'assembly.locating_pin_reference':'','assembly.slot_lengths_mm':{},'assembly.slot_axes':{},'assembly.same_part_left_right':false,'assembly.interchangeability_reference':'',
    'drawing.bend_model':{enabled:false,method:'explicit_chain',source_reference:'',approved_by:'',cpk:1.33,samples:200000,seed:42,position_diameter_mm:0.5,bend_angle_half_tolerance_deg:1,feature_position_half_tolerance_mm:0,bends:[],feature_chains:{},datum_a:'',datum_b:'locating_hole_B',datum_c:'locating_slot_C',derive_from_sheet:true,allow_legacy_feature_chain:false,datum_alignment:'abc',coplanarity_limit_mm:1,four_foot_centres_mm:[],mating_nut_position_diameter_mm:null,minimum_fit_probability:0.9973},
    'narration.enabled':false,'narration.model':'deepseek-r1:7b','narration.timeout_s':20
  };

  function getPath(object, path) { return path.split('.').reduce((value, key) => value?.[key], object); }
  function setPath(object, path, value) { const parts=path.split('.');const key=parts.pop();let current=object;for(const part of parts) current=current[part]??=( {} );current[key]=value; }
  function withInputDefaults(value) { const next=clone(value);for(const [path,fallback] of Object.entries(inputDefaults))if(getPath(next,path)===undefined)setPath(next,path,clone(fallback));return next; }
  function notify(message, success=false) { if(!active||destroyed)return;$('alert-text').textContent=message; $('alert').classList.toggle('success',success);$('alert').hidden=false;if(!success&&onError)onError(message); }
  function clearNotice() { $('alert').hidden=true; }
  function markDirty() { editVersion++;dirty=true;$('settings-dirty').hidden=false;updateButtons(); }
  function formatNumber(value, digits=3) { return typeof value==='number' && Number.isFinite(value) ? value.toLocaleString(undefined,{maximumFractionDigits:digits}) : value == null ? '—' : String(value); }
  function percent(value,digits=3) { return typeof value==='number' && Number.isFinite(value)?formatNumber(value*100,digits)+'%':'—'; }
  function formatDate(value) { const date=new Date(value);return Number.isNaN(+date)?'':date.toLocaleString(); }
  function running() { return data?.job?.status==='RUNNING'; }
  function endpoint() { return '/api/downstream/'+encodeURIComponent(run); }
  async function request(path, options={}) {
    const response=await fetch(path,{...options,headers:{'Content-Type':'application/json',...(options.headers||{})}});
    let result;
    try { result=await response.json(); } catch { throw new Error('The workbench returned an unreadable response ('+response.status+').'); }
    if(!response.ok) throw new Error(result.error||('Request failed ('+response.status+').'));
    return result;
  }
  async function post(body) { return request(endpoint(),{method:'POST',body:JSON.stringify(body)}); }
  function syncUrl() { if(!standalone)return;const next=new URL(location.href);next.searchParams.set('run',run);next.searchParams.set('stage',stage);history.replaceState(null,'',next); }

  function pill(value, kind) {
    const text=String(value??'Pending');
    const color=kind || (/^(PASS|ELIGIBLE|COMPLETED|APPROVED|CURRENT|CALCULATED|LOCATED)$/.test(text)?'green':/FAIL|FAILED|ERROR|INTERRUPTED/.test(text)?'red':/OPEN|PENDING|DRAFT|NOT_|REQUIRED|STALE|FLAGGED|INCOMPLETE|CAD_ONLY|SCREENING/.test(text)?'amber':'neutral');
    return '<span class="pill '+color+'">'+esc(text.replaceAll('_',' '))+'</span>';
  }
  function metric(value,label,detail='') { return '<div class="metric"><span>'+esc(label)+'</span><strong>'+esc(value)+'</strong>'+(detail?'<small>'+esc(detail)+'</small>':'')+'</div>'; }
  function table(columns, rows, empty='No records available.') {
    if(!rows?.length) return '<p class="small-note">'+esc(empty)+'</p>';
    return '<div class="table-wrap"><table><thead><tr>'+columns.map(c=>'<th scope="col">'+esc(c.label)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+columns.map(c=>'<td'+(c.long?' class="long"':'')+'>'+(c.render?c.render(row):esc(formatNumber(getPath(row,c.key))))+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
  }
  function details(label, object) { const content=JSON.stringify(object,(key,value)=>['author','attribution','credit','repository','repository_url','source_repository'].includes(key)?undefined:value,2);return '<details class="raw-details"><summary>'+esc(label)+'</summary><pre>'+esc(content)+'</pre></details>'; }
  function downloadUrl(path) { return '/api/runs/'+encodeURIComponent(run)+'/files/'+String(path).split('/').map(encodeURIComponent).join('/'); }
  function fileLink(path,label) { const name=path.split('/').pop();const type=name.includes('.')?name.split('.').pop().toUpperCase():'FILE';return '<a class="file" href="'+esc(downloadUrl(path))+'" target="_blank" rel="noopener"><span class="type">'+esc(type)+'</span><span class="filename">'+esc(label||name)+'</span><span class="arrow" aria-hidden="true">↗</span></a>'; }

  function renderTabs() {
    if(!standalone)return;
    $('stage-tabs').innerHTML=Object.entries(stages).map(([key,info])=>{
      const value=data?.stages?.[key];
      const subtitle=value?.approved?'Reviewed':value?.report?(value.current?'Report ready':'Stale report'):'Not generated';
      return '<button type="button" data-stage="'+key+'"'+(key===stage?' aria-current="step"':'')+'><span class="tab-number">'+key+'</span><span class="tab-copy"><strong>'+esc(info.short)+'</strong><small>'+subtitle+'</small></span></button>';
    }).join('');
  }
  function parseControl(control) {
    const type=control.dataset.kind;
    if(type==='boolean') return control.checked;
    const raw=control.value.trim();
    if(type==='json') { try { return JSON.parse(raw||'null'); } catch { throw new Error(control.dataset.label+' must contain valid JSON.'); } }
    if(type==='number'||type==='integer') {
      if(!raw) return null;
      const value=Number(raw);
      if(!Number.isFinite(value)||(type==='integer'&&!Number.isInteger(value))) throw new Error(control.dataset.label+' must be '+(type==='integer'?'an integer.':'a finite number.'));
      return value;
    }
    return control.value;
  }
  function collectSettings() {
    if(!settings) throw new Error('Wait for the source run settings to load.');
    if(advancedDirty) {
      let value;try { value=JSON.parse($('settings-json').value); } catch { throw new Error('The complete settings editor contains invalid JSON.'); }
      if(!value || Array.isArray(value)||typeof value!=='object') throw new Error('Run settings must be a JSON object.');
      settings=withInputDefaults(value);
      fullSettingsDirty=true;advancedDirty=false;
      renderConfig();
      return clone(settings);
    }
    const next=clone(settings);
    $('settings-fields').querySelectorAll('[data-path]').forEach(control=>setPath(next,control.dataset.path,parseControl(control)));
    settings=next;
    $('settings-json').value=pretty(settings);
    return clone(settings);
  }
  function renderConfig() {
    const info=stages[stage];
    $('settings-intro').textContent=info.intro;
    $('settings-fields').innerHTML=[...definitions[stage],...narrationFields].map(([path,label,type,help])=>{
      const value=getPath(settings,path);
      const id=instanceId+'-field-'+path.replaceAll('.','-');
      const attributes=' id="'+id+'" data-path="'+path+'" data-kind="'+type+'" data-label="'+esc(label)+'"';
      if(type==='boolean') return '<label class="check-row" for="'+id+'"><input type="checkbox"'+attributes+(value?' checked':'')+'><span>'+esc(label)+(help?'<small>'+esc(help)+'</small>':'')+'</span></label>';
      let input;
      if(type==='json') input='<textarea'+attributes+' rows="'+(path.endsWith('stacks')||path.endsWith('fasteners')?'7':'4')+'" spellcheck="false">'+esc(pretty(value??null))+'</textarea>';
      else if(type==='select') input='<select'+attributes+'>'+help.split('|').map(option=>'<option value="'+esc(option)+'"'+(value===option?' selected':'')+'>'+esc(optionLabels[option]||option.replaceAll('_',' '))+'</option>').join('')+'</select>';
      else input='<input'+attributes+' type="'+(type==='text'?'text':'number')+'"'+(type==='number'?' step="any"':'')+' value="'+esc(value??'')+'">';
      return '<label for="'+id+'">'+esc(label)+input+(help&&type!=='select'?'<span class="help">'+esc(help)+'</span>':'')+'</label>';
    }).join('');
    $('solve-option').hidden=stage!=='M9';
    $('generate').textContent=stage==='M10'?'Run design study':stage==='M13'?'Generate draft drawing':'Generate '+stage+' report';
    $('settings-json').value=pretty(settings);
    $('settings-dirty').hidden=!dirty;
    updateButtons();
  }
  function renderHeading() {
    $('stage-kicker').textContent=stage+' / ENGINEER REVIEW';
    $('stage-title').textContent=stages[stage].title;
    $('stage-description').textContent=stages[stage].description;
  }
  function reportBody(report) {
    if(stage==='M9') {
      const cases=report.cases||[];
      let html='<div class="metrics">'+metric(cases.length,'Planned CAE cases')+metric(cases.filter(c=>c.solver_status==='COMPLETED').length,'Solver completed')+metric(cases.filter(c=>c.acceptance_outcome==='PASS').length,'Numeric acceptance PASS')+metric(cases.filter(c=>c.model_currency!=='CURRENT').length,'Evidence not current')+'</div>';
      html+='<p class="small-note">A numerical PASS applies to the captured criterion. Screening-only or unvalidated evidence cannot establish engineering release.</p>';
      html+=table([{label:'Activity',key:'dvp_id'},{label:'Solver',render:r=>pill(r.solver_status)},{label:'Currency',render:r=>pill(r.model_currency)},{label:'Acceptance',render:r=>pill(r.acceptance_outcome)},{label:'Engineering validity',key:'engineering_validity',long:true}],cases);
      html+='<h4>Criterion measurements</h4>';
      const criteria=cases.flatMap(c=>(c.criteria||[]).map(item=>({...item,activity:c.dvp_id})));
      html+=table([{label:'Activity',key:'activity'},{label:'Metric',key:'metric'},{label:'Value',render:r=>esc(formatNumber(r.value))+' '+esc(r.unit||'')},{label:'Limit',render:r=>esc(r.operator)+' '+esc(formatNumber(r.limit))+' '+esc(r.unit||'')},{label:'Outcome',render:r=>pill(r.status)}],criteria);
      html+=details('Requirement traceability ('+(report.rtm?.length||0)+' requirements)',report.rtm||[]);
      html+=details('Hotspot inspection',report.hotspots||[]);
      return html;
    }
    if(stage==='M10') {
      const trials=report.trials||[];
      const selected=report.suggested_trial;
      let html='<div class="metrics">'+metric(trials.length,'Evaluated trials')+metric(trials.filter(t=>t.status==='ELIGIBLE').length,'Eligible screening trials')+metric(selected?formatNumber(selected.mass_g,2)+' g':'—','Suggested CAD mass')+metric(Object.keys(report.surrogate_error||{}).length,'Surrogate responses')+'</div>';
      if(selected) html+='<div class="result-callout"><strong>Suggested trial: '+esc(selected.id)+'</strong><br>'+esc(Object.entries(selected.parameters||{}).map(([key,value])=>key+' = '+formatNumber(value,4)).join(' · '))+'</div>';
      if(report.endpoint_policy)html+='<p class="small-note">'+esc(report.endpoint_policy)+'</p>';
      html+=table([{label:'Trial',key:'id'},{label:'Status',render:r=>pill(r.status)},{label:'Nominal mass (g)',key:'mass_g'},{label:'Thin gauge (mm)',key:'endpoint_results.minimum.thickness_mm'},{label:'Thin first mode (Hz)',key:'endpoint_results.minimum.first_mode'},{label:'Thick mass (g)',key:'endpoint_results.maximum.mass_g'},{label:'Nominal first mode (Hz)',key:'first_mode'}],trials);
      const errors=Object.entries(report.surrogate_error||{}).map(([name,value])=>({name,...value}));
      html+='<h4>Held-out surrogate validation</h4>'+table([{label:'Response / endpoint',key:'name'},{label:'Folds',key:'validation_folds'},{label:'CV RMSE',render:r=>esc(formatNumber(r.cv_rmse??r.loo_rmse))},{label:'Maximum CV error',render:r=>esc(formatNumber(r.cv_max_abs_error??r.loo_max_abs_error))},{label:'R²',key:'cv_r2'},{label:'RMSE (% of range)',key:'cv_rmse_percent_range'},{label:'Samples',key:'samples'}],errors,'A surrogate needs enough complete endpoint FEA samples to estimate held-out error.');
      html+='<h4>Robustness</h4>'+pill(report.robustness?.status||'NOT_EVALUATED');
      if(report.robustness?.passing_fraction!=null) html+='<p class="small-note">'+esc(formatNumber(report.robustness.passing_fraction*100,3))+'% passing in '+esc(report.robustness.samples)+' samples; '+esc(report.robustness.outside_doe)+' outside the DOE.</p>';
      if(report.robustness?.reason||report.robustness?.note) html+='<p class="small-note">'+esc(report.robustness.reason||report.robustness.note)+'</p>';
      if(report.confirmation?.run_id) html+='<div class="result-callout">Full-CAE confirmation '+pill(report.confirmation.status||'REVIEW_REQUIRED')+': <a href="/downstream?run='+encodeURIComponent(report.confirmation.run_id)+'&stage=M9">'+esc(report.confirmation.run_id)+'</a>.'+(report.confirmation.memory_limited?' Memory limited; full confirmation is incomplete.':'')+' Review that run’s evidence before continuing with the changed design.</div>';
      if(report.profile_source)html+=details('Study profile and method',report.profile_source);
      return html+details('Trial parameters, endpoints and solver findings',trials);
    }
    if(stage==='M11') {
      const rules=report.rules||[];
      let html='<div class="metrics">'+metric(rules.filter(r=>r.status==='PASS').length,'Rules passing')+metric(rules.filter(r=>r.status==='FAIL').length,'Rules failing')+metric(rules.filter(r=>r.status==='NOT_EVALUATED').length,'Rules unevaluated')+metric(report.flat?formatNumber(report.flat.blank_mm?.[0])+' × '+formatNumber(report.flat.blank_mm?.[1]):'—','Main developed blank','mm')+'</div>';
      html+=table([{label:'Rule / requirement',render:r=>esc(r.label||r.rule)+'<br><span class="muted">'+esc(r.requirement||'')+'</span>',long:true},{label:'Feature',key:'feature'},{label:'Measured (mm)',key:'value_mm'},{label:'Limit (mm)',key:'limit_mm'},{label:'Margin (mm)',key:'margin_mm'},{label:'Status',render:r=>pill(r.status)}],rules);
      if(report.flat_range?.length)html+='<h4>Uncalibrated K-factor development range</h4><p class="small-note">Both draft DXFs are available below. This range does not establish the production cutting blank.</p>'+table([{label:'Range end',key:'label'},{label:'K-factor',key:'k_factor'},{label:'Main blank (mm)',render:r=>esc((r.blank_mm||[]).map(v=>formatNumber(v)).join(' × '))},{label:'Status',render:r=>pill(r.status)}],report.flat_range);
      if(report.stock_checks?.length) html+='<h4>Stocked-sheet fit</h4>'+table([{label:'Blank',key:'blank'},{label:'Size (mm)',render:r=>esc((r.size_mm||[]).join(' × '))},{label:'Stock (mm)',render:r=>esc((r.stock_mm||[]).join(' × '))},{label:'Outcome',render:r=>pill(r.status)}],report.stock_checks);
      if(report.bend_allowances?.length) html+='<h4>Bend allowances and springback</h4>'+table([{label:'Bend',key:'tag'},{label:'Target angle (deg)',key:'angle_deg'},{label:'Neutral strip (mm)',key:'strip_mm'},{label:'Method',key:'springback_method'},{label:'Overbend (deg)',key:'overbend_deg'},{label:'Tool rotation proposal (deg)',key:'proposed_tool_rotation_deg'}],report.bend_allowances)+details('Springback assumptions, equations and sources',report.bend_allowances.map(b=>({tag:b.tag,calculation:b.calculation,review_reference:b.review_reference})));
      if(report.parameter_fix_search)html+='<h4>Verified parameter-fix search</h4>'+pill(report.parameter_fix_search.status)+'<p class="small-note">'+esc(report.parameter_fix_search.evaluations??0)+' candidate CAD rebuilds. '+esc(report.parameter_fix_search.note||'Corrections remain proposals until approved by an engineer.')+'</p>';
      const proposals=report.proposed_fixes||[];
      html+=table([{label:'Finding',key:'finding',long:true},{label:'Parameter proposal',render:r=>esc(r.parameter_changes?Object.entries(r.parameter_changes).map(([key,value])=>key+' = '+formatNumber(value)).join('; '):r.proposal),long:true},{label:'State',render:r=>pill(r.status||'PENDING_REVIEW')}],proposals,'No parameter correction is proposed.');
      return html+details('Parameter-fix evidence and search trials',report.parameter_fix_search||proposals);
    }
    if(stage==='M12') {
      const checks=report.tool_access||[];
      let html='<div class="metrics">'+metric(report.interfaces?.length||0,'Registered interfaces')+metric(checks.filter(r=>r.status==='PASS').length,'Tool access passing')+metric(checks.filter(r=>r.status==='FAIL').length,'Tool access failing')+metric(report.weld_checks?.length||0,'Weld geometry checks')+'</div>';
      html+=table([{label:'Interface',key:'interface'},{label:'Available radial (mm)',key:'available_radius_mm'},{label:'Required radius (mm)',key:'required_radius_mm'},{label:'Radial',render:r=>pill(r.radial_status||'NOT_EVALUATED')},{label:'Axial',render:r=>pill(r.axial_status||'NOT_EVALUATED')},{label:'Outcome',render:r=>pill(r.status)}],checks);
      const orientation=report.orientation;
      if(orientation){html+='<h4>Reversed / mirrored locating-pattern test</h4>'+pill(orientation.status)+'<p class="small-note">'+esc(orientation.note||orientation.reason||'')+'</p>'+table([{label:'Orientation',key:'orientation'},{label:'Fits nominal pins?',render:r=>esc(r.can_fit_nominal_pins===true?'Yes':r.can_fit_nominal_pins===false?'No':'Unevaluated')},{label:'Feature assignment',render:r=>esc((r.feature_assignment||[]).join(' → '))},{label:'Outcome',render:r=>pill(r.status)}],orientation.checks||[]);}
      if(report.sequence?.length) html+='<h4>Draft assembly sequence</h4><ol class="subtle-list">'+report.sequence.map(item=>'<li>'+esc(item)+'</li>').join('')+'</ol>';
      return html+details('Interface and fastener register',report.interfaces||[])+details('Collision and weld findings',{tool_access:checks,weld_checks:report.weld_checks||[]});
    }
    const stack=report.tolerance_stack||{};
    let html='<div class="metrics">'+metric(report.dimensions?.length||0,'Dimensioned features')+metric(Object.keys(report.datums||{}).length,'Datums')+metric(report.special_characteristics?.length||0,'Special characteristics')+metric(stack.assembly_pass_probability==null?'—':formatNumber(stack.assembly_pass_probability*100,3)+'%','Simulated assembly fit')+'</div>';
    html+='<h4>Datum proposal</h4>'+table([{label:'Datum',key:'datum'},{label:'CAD region',key:'region',long:true}],Object.entries(report.datums||{}).map(([datum,region])=>({datum,region})));
    html+='<h4>Tolerance stack</h4>'+pill(stack.status||'NOT_EVALUATED');
    if(stack.confidence_95) html+='<p class="small-note">95% confidence interval: '+stack.confidence_95.map(n=>esc(formatNumber(n*100,4))+'%').join(' – ')+'. Target: '+esc(formatNumber(stack.target_probability*100,4))+'%. '+esc(stack.samples)+' samples, seed '+esc(stack.seed)+'.</p>';
    html+='<p class="small-note">'+esc(stack.model||stack.reason||'')+'</p>';
    html+=table([{label:'Hole',key:'tag'},{label:'Clearance (mm)',key:'available_radial_clearance_mm'},{label:'P99.73 error (mm)',key:'p9973_radial_error_mm'},{label:'P(fit)',render:r=>esc(formatNumber(r.pass_probability*100,4))+'%'}],stack.holes||[]);
    const bend=report.bend_aware||stack.bend_aware;
    if(bend){
      html+='<h4>Bend-aware positional capability</h4>'+pill(bend.status)+'<p class="small-note">'+esc(bend.method||bend.reason||'')+'</p>';
      html+='<p class="small-note">'+esc(bend.samples??'—')+' samples; seed '+esc(bend.seed??'—')+'. '+esc(bend.distribution||bend.capability?.source||'')+'</p>';
      html+=table([{label:'Feature',key:'tag'},{label:'Bends',render:r=>esc((r.bends||[]).join(' → '))},{label:'Position limit Ø (mm)',render:r=>esc(formatNumber(r.limit_mm??r.position_diameter_mm))},{label:'P(within tolerance)',render:r=>esc(percent(r.pass_probability,4))},{label:'Error statistic',render:r=>esc(r.p9973_mm!=null?'P99.73 diametrical':r.p99_radial_error_mm!=null?'P99 radial':'—')},{label:'Error (mm)',render:r=>esc(formatNumber(r.p9973_mm??r.p99_radial_error_mm))},{label:'Outcome',render:r=>pill(r.status)}],bend.holes||[]);
      const cop=bend.four_foot_coplanarity||{};
      html+='<h4>Four-foot coplanarity</h4>'+pill(cop.status||'NOT_EVALUATED')+'<p class="small-note">Within tolerance: '+esc(percent(cop.pass_probability??cop.share_within,4))+'; limit '+esc(formatNumber(cop.limit_mm))+' mm. '+esc(cop.model||cop.basis||cop.reason||'')+'</p>';
      const fit=bend.floor_bolt_fit||{};
      html+='<h4>Floor bolt / mating-nut position budget</h4>'+pill(fit.status||'NOT_EVALUATED')+'<p class="small-note">Mating-nut diametrical tolerance: '+esc(formatNumber(fit.allowable_mating_nut_position_diameter_mm??fit.floor_budget_dia_mm))+' mm. '+esc(fit.method||fit.note||fit.reason||'')+'</p>';
      html+=details('Bend-chain inputs, datum method and capability assumptions',bend);
    }
    html+=table([{label:'Feature',key:'tag'},{label:'Kind',key:'kind'},{label:'Size (mm)',key:'size_mm'},{label:'Source XYZ (mm)',render:r=>esc((r.position_mm||[]).map(v=>formatNumber(v)).join(', '))}],report.dimensions||[]);
    return html+details('Special-characteristic register',report.special_characteristics||[]);
  }

  function renderArtifacts(report) {
    const artifacts=Object.keys(report?.artifacts||{});
    const roots=artifacts.filter(path=>path.split('/').length===2);
    const nested=artifacts.filter(path=>path.split('/').length>2);
    let html=roots.map(path=>fileLink(path)).join('');
    if(data?.release && stage==='M13') {
      html='<p class="small-note">Released package: '+(data.release_current?'current':'stale or awaiting current reviews')+'</p>'+Object.keys(data.release.files||{}).map(name=>fileLink('m13_downstream/'+name)).join('')+html;
    }
    if(nested.length) html+='<details class="artifact-details"><summary>'+nested.length+' supporting CAD, trial and model files</summary>'+nested.map(path=>fileLink(path,path.split('/').slice(1).join('/'))).join('')+'</details>';
    $('artifacts').innerHTML=html||'<p class="muted small">Files appear after this stage generates successfully.</p>';
    $('artifact-count').textContent=artifacts.length?artifacts.length+' source-linked files':'';
  }
  function updateButtons() {
    const item=data?.stages?.[stage];
    if(!root||!bound)return;
    const blocked=!active||!run||!settings||busy||running();
    $('generate').disabled=blocked;
    $('save-settings').disabled=blocked;
    $('apply-json').disabled=blocked;
    $('approve').disabled=blocked||dirty||!item?.current||!item?.report?.review_ready;
    $('needs-changes').disabled=blocked||dirty||!item?.current;
    $('release').hidden=stage!=='M13';
    $('release').disabled=blocked||dirty||!item?.approved||!data?.stages?.M11?.approved||!data?.stages?.M12?.approved;
    if(standalone)$('run-select').disabled=busy;
  }
  function render() {
    renderTabs();renderHeading();
    const value=data?.stages?.[stage];const report=value?.report;
    let label='Not generated',kind='neutral';
    if(report) {label=value.approved?'Engineer approved':!value.current?'Stale report':report.status||'Review required';kind=value.approved?'green':!value.current?'red':'amber';}
    if(running()&&data.job.stage===stage) {label='Generating';kind='blue';}
    $('stage-status').className='pill '+kind;$('stage-status').textContent=label;
    $('report-time').textContent=report?'Generated '+formatDate(report.created_at):'';
    const scope=report?.review_scope?'<div class="result-callout"><strong>Review scope</strong><br>'+esc(report.review_scope)+(report.selection_note?'<br>'+esc(report.selection_note):'')+'</div>':'';
    const narration=report?.narration;
    const explanation=narration?'<div class="result-callout"><strong>Checked explanation</strong> '+pill(narration.source==='model'?'LOCAL MODEL':'RULES FALLBACK',narration.source==='model'?'green':'neutral')+'<p>'+esc(narration.text||'')+'</p>'+(narration.reason?'<p class="small-note">'+esc(narration.reason)+'</p>':'')+'<small>'+esc(narration.scope||'Text explains computed facts; it does not change engineering results or approvals.')+'</small></div>':'';
    $('report-body').innerHTML=report?(!value.current?'<div class="result-callout">This saved report is stale. Regenerate it against the current source run and inputs before relying on it.</div>':'')+scope+explanation+reportBody(report):'<div class="empty"><strong>'+esc(stages[stage].short)+' is ready to start.</strong><p>Review the inputs, then generate this stage. The source run and completed M4–M8 outputs are preserved.</p></div>';
    const open=report?.open_items||[];
    $('findings-panel').hidden=!open.length;$('findings-count').textContent=open.length+' open';
    $('findings').innerHTML=open.map(item=>'<li>'+esc(item)+'</li>').join('');
    renderArtifacts(report);
    const review=value?.review;
    $('review-status').className='pill '+(value?.approved?'green':review?.decision==='needs_changes'?'amber':'neutral');
    $('review-status').textContent=value?.approved?'Approved':review?.decision==='needs_changes'?'Needs changes':review?'Review stale':'Pending';
    $('review-record').hidden=!review;
    $('review-record').innerHTML=review?'<strong>'+esc(review.engineer)+'</strong><br>'+esc(review.reference)+'<br><span class="muted">'+esc(formatDate(review.at))+'</span>'+(review.notes?'<br>'+esc(review.notes):''):'';
    $('review-help').textContent=dirty?'Save or generate with your input edits before recording a review.':!report?'Generate a report before recording the engineer’s decision.':!value.current?'Regenerate the stale report before recording a new review.':report.review_ready?(report.review_scope||'Automated checks are ready for the engineer’s review. Approval is a recorded human decision.'):'Resolve the open checks to enable approval. You can record a needs-changes decision now.';
    $('release-state').hidden=stage!=='M13'||!data?.release;
    $('release-state').textContent=data?.release?(data.release_current?'Released drawing package is current.':'The saved release is stale; regenerate and review the affected stages.') : '';
    $('release-state').className='small '+(data?.release_current?'muted':'dirty');
    $('job-status').textContent=data?.job?.status?data.job.stage+' · '+data.job.status.replaceAll('_',' '):'Idle';
    const log=$('job-log');const nearBottom=log.scrollHeight-log.scrollTop-log.clientHeight<60;log.textContent=data?.job?.log||'No downstream job has run yet.';if(nearBottom)log.scrollTop=log.scrollHeight;
    $('job-error').hidden=!data?.job?.error;$('job-error').textContent=data?.job?.error||'';
    if(standalone){$('overall-status').className='overall '+(running()?'running':'connected');
    $('overall-status').innerHTML='<span class="status-dot"></span><span>'+esc(running()?data.job.stage+' worker running locally':'Source run connected · '+run)+'</span>';}
    if(!standalone&&$('context-run'))$('context-run').textContent='Source run: '+run;
    updateButtons();
  }

  async function refresh(initial=false) {
    if(!active||destroyed||!root||!bound||!run||loadingGeneration===generation)return;
    const epoch=generation,selectedRun=run,selectedStage=stage;
    loadingGeneration=epoch;
    try {
      const result=await request(endpoint());
      if(!current(epoch,selectedRun,selectedStage))return;
      data=result;
      if(initial||!settings) {
        const draft=drafts.get(draftKey());
        settings=withInputDefaults(result.settings);
        if(draft?.dirty){
          if(draft.fullSettingsDirty)settings=withInputDefaults(draft.settings);
          else for(const [path] of [...definitions[stage],...narrationFields])setPath(settings,path,clone(getPath(draft.settings,path)??null));
        }
        dirty=!!draft?.dirty;advancedDirty=!!draft?.advancedDirty;fullSettingsDirty=!!draft?.fullSettingsDirty;
        renderConfig();restoreDraft(draft);
      } else if(!dirty&&!advancedDirty&&!fullSettingsDirty) {
        const latest=withInputDefaults(result.settings);
        if(pretty(latest)!==pretty(settings)){settings=latest;renderConfig();}
      }
      render();
    } catch(error) { if(current(epoch,selectedRun,selectedStage))notify(error.message); }
    finally { if(loadingGeneration===epoch)loadingGeneration=null; }
  }
  async function submitSettings(generate=false) {
    if(!active||busy||running())return;
    const epoch=generation,selectedRun=run,selectedStage=stage;
    try {
      const payload=collectSettings(),submittedVersion=editVersion;
      clearNotice();busy=true;updateButtons();
      const solve=stage==='M9'&&$('solve-all').checked;
      await post({action:generate?'generate':'settings',stage:selectedStage,settings:payload,solve});
      if(!current(epoch,selectedRun,selectedStage))return;
      if(editVersion===submittedVersion){dirty=false;fullSettingsDirty=false;drafts.delete(draftKey());$('settings-dirty').hidden=true;}
      if(generate) { $('job-panel').open=true;notify(selectedStage+' started. You can continue inspecting its saved report while the worker runs.',true); }
      else notify('Run inputs saved. Reports affected by the change now need regeneration.',true);
      await refresh();
    } catch(error) { if(current(epoch,selectedRun,selectedStage))notify(error.message); }
    finally { if(current(epoch,selectedRun,selectedStage)){busy=false;updateButtons();} }
  }
  async function recordDecision(decision) {
    if(!active||busy||!$('review-form').reportValidity())return;
    const epoch=generation,selectedRun=run,selectedStage=stage;
    try {
      busy=true;updateButtons();clearNotice();
      await post({action:'review',stage:selectedStage,decision,engineer:$('review-engineer').value,reference:$('review-reference').value,notes:$('review-notes').value});
      if(!current(epoch,selectedRun,selectedStage))return;
      notify('Engineer decision recorded for '+selectedStage+'.',true);await refresh();
    } catch(error) { if(current(epoch,selectedRun,selectedStage))notify(error.message); }
    finally {if(current(epoch,selectedRun,selectedStage)){busy=false;updateButtons();}}
  }
  async function releaseDrawing() {
    if(!active||busy||!$('review-form').reportValidity())return;
    const epoch=generation,selectedRun=run,selectedStage=stage;
    try {
      busy=true;updateButtons();clearNotice();
      await post({action:'release',engineer:$('review-engineer').value,reference:$('review-reference').value});
      if(!current(epoch,selectedRun,selectedStage))return;
      notify('Drawing release recorded. Download the released PDF and DXF from Report files.',true);await refresh();
    } catch(error) { if(current(epoch,selectedRun,selectedStage))notify(error.message); }
    finally {if(current(epoch,selectedRun,selectedStage)){busy=false;updateButtons();}}
  }
  function bind() {
    if(bound)return;
    bound=true;
    listen($('alert-close'),'click',clearNotice);
    listen($('settings-fields'),'input',()=>{advancedDirty=false;markDirty();});
    listen($('settings-fields'),'change',()=>{advancedDirty=false;markDirty();});
    listen($('settings-json'),'input',()=>{advancedDirty=true;markDirty();});
    listen($('advanced-settings'),'toggle',()=>{if(active&&$('advanced-settings').open&&!advancedDirty&&settings){try{collectSettings();}catch(error){notify(error.message);}}});
    listen($('apply-json'),'click',()=>{try{collectSettings();renderConfig();markDirty();notify('JSON applied to the input form. Save or generate to persist it.',true);}catch(error){notify(error.message);}});
    listen($('settings-form'),'submit',event=>{event.preventDefault();event.stopPropagation();submitSettings(true);});
    listen($('save-settings'),'click',()=>submitSettings(false));
    listen($('review-form'),'submit',event=>{event.preventDefault();event.stopPropagation();recordDecision('approved');});
    listen($('needs-changes'),'click',()=>recordDecision('needs_changes'));
    listen($('release'),'click',releaseDrawing);
    if(standalone){
      listen($('stage-tabs'),'click',event=>{
        const button=event.target.closest('[data-stage]');if(!button||button.dataset.stage===stage)return;
        setContext({run,stage:button.dataset.stage,container:root}).catch(error=>notify(error.message));
      });
      listen($('run-select'),'change',event=>setContext({run:event.target.value,stage,container:root}).catch(error=>notify(error.message)));
    } else {
      // Embedded controls must never act as navigation for their parent workbench.
      listen(root,'click',event=>{if(event.target.closest('[data-stage]'))event.stopPropagation();});
    }
  }
  async function mount(target,epoch) {
    if(standalone){bind();return;}
    if(!root){
      fragmentPromise??=fetch('/static/downstream-panel.html').then(response=>{if(!response.ok)throw new Error('Engineer review controls could not be loaded.');return response.text();}).catch(error=>{fragmentPromise=null;throw error;});
      const html=await fragmentPromise;
      if(!current(epoch)||host!==target)return;
      root=document.createElement('section');root.className='downstream-review-panel';root.dataset.reviewInstance=instanceId;
      root.innerHTML=html;
      const ids=new Map();
      root.querySelectorAll('[id]').forEach(node=>{const old=node.id;ids.set(old,instanceId+'-'+old);node.dataset.reviewId=old;node.id=ids.get(old);});
      root.querySelectorAll('[for],[aria-labelledby],[aria-describedby]').forEach(node=>{for(const attr of ['for','aria-labelledby','aria-describedby'])if(node.hasAttribute(attr))node.setAttribute(attr,node.getAttribute(attr).split(/\s+/).map(id=>ids.get(id)||id).join(' '));});
      if(!document.querySelector('link[data-downstream-review-style]')){const link=document.createElement('link');link.rel='stylesheet';link.href='/static/downstream-panel.css';link.dataset.downstreamReviewStyle='';document.head.append(link);}
      bind();
    }
    if(current(epoch)&&host===target&&root.parentElement!==target)target.append(root);
  }
  async function setContext({run:nextRun='',stage:nextStage=null,container:nextHost=null}={}) {
    if(destroyed)return;
    const nextActive=!!(nextRun&&stages[nextStage]&&nextHost);
    const normalizedStage=stages[nextStage]?nextStage:'M9';
    if(nextActive===active&&nextRun===run&&normalizedStage===stage&&nextHost===host&&(!nextActive||(root&&bound))){if(active&&!settings)await refresh(true);return;}
    remember();
    // Invalidate stale reads and mutation completions before the first await.
    const epoch=++generation;
    active=nextActive;run=String(nextRun||'');stage=stages[nextStage]?nextStage:'M9';host=nextHost;
    data=null;settings=null;dirty=false;advancedDirty=false;fullSettingsDirty=false;busy=false;loadingGeneration=null;
    if(root&&!standalone)root.remove();
    if(!active)return;
    await mount(nextHost,epoch);
    if(!current(epoch)||!root)return;
    clearNotice();$('review-engineer').value='';$('review-reference').value='';$('review-notes').value='';$('solve-all').checked=false;
    $('advanced-settings').open=false;
    renderTabs();renderHeading();$('settings-fields').innerHTML='';$('settings-json').value='';
    $('settings-intro').textContent='Loading this source run’s inputs…';
    $('settings-dirty').hidden=true;syncUrl();if(standalone)$('run-select').value=run;
    render();
    await refresh(true);
  }
  function destroy() {
    if(destroyed)return;
    remember();destroyed=true;active=false;generation++;
    if(timer)clearInterval(timer);
    for(const remove of listeners)remove();
    if(!standalone)root?.remove();
    root=null;host=null;data=null;settings=null;drafts.clear();
  }
  async function startStandalone() {
    bind();
    const url=new URL(location.href),requestedRun=url.searchParams.get('run')||'',requestedStage=url.searchParams.get('stage')||'M9';
    try {
      const runs=await request('/api/runs');
      if(!Array.isArray(runs)||!runs.length)throw new Error('No saved runs are available. Create or unpack an M4–M8 run first.');
      $('run-select').innerHTML=runs.map(item=>'<option value="'+esc(item.id)+'">'+esc(item.id)+'</option>').join('');
      await setContext({run:runs.some(item=>item.id===requestedRun)?requestedRun:runs[0].id,stage:stages[requestedStage]?requestedStage:'M9',container:root});
    } catch(error){notify(error.message);$('overall-status').textContent='Local workbench unavailable';}
    timer=setInterval(()=>{if(!document.hidden&&!busy)refresh();},5000);
    listen(document,'visibilitychange',()=>{if(!document.hidden&&!busy)refresh();});
  }
  return {setContext,refresh,destroy,...(standalone?{startStandalone}:{})};
  }
  window.VAIPERReviewPanel={createReviewPanel};
  if(/^\/downstream\/?$/.test(location.pathname)&&document.getElementById('settings-form')&&document.getElementById('run-select'))createReviewPanel({standalone:true,container:document}).startStandalone();
})();
