import {createSimulationViewer, scalarStatistics, colorScale} from './simulation-viewer.js';

const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number = value => Number.isFinite(value) ? Number(value).toLocaleString(undefined,{maximumSignificantDigits:5}) : '—';
const FIELD_LABELS = {mesh:'Mesh and setup',displacement:'Total displacement',von_mises:'Equivalent stress · von Mises'};

export function createSimulationPanel(host,{onCaseChange=()=>{}}={}) {
  let run='', stage=null, epoch=0, controller=null, viewer=null, payload=null, cases=[], caseId='', frame='', field='mesh', active=false, disposed=false;
  let meshVisible=false, boundaryVisible=true, deformation=0, animated=false, suggestedScale=1, fieldChosen=false;
  const $ = name => host.querySelector('[data-sim="'+name+'"]');
  host.innerHTML = `<article class="simulation-workspace" aria-label="Interactive finite element results">
    <header class="simulation-heading"><div><span class="simulation-eyebrow">SIMULATION WORKSPACE</span><h3>Inspect the solution in 3D</h3><p data-sim="context">Saved mesh and solver fields</p></div><button type="button" data-sim="refresh">Refresh results</button></header>
    <div class="simulation-controls">
      <label>Load case<select data-sim="case" aria-label="Simulation load case"></select></label>
      <label>Display<select data-sim="field" aria-label="Simulation result field"><option value="mesh">Mesh and setup</option><option value="displacement" disabled>Total displacement · mm</option><option value="von_mises" disabled>Equivalent stress · MPa</option></select></label>
      <label data-sim="frame-label" hidden>Result frame<select data-sim="frame" aria-label="Result frame"></select></label>
    </div>
    <div class="simulation-viewport" data-sim="viewport">
      <div class="simulation-canvas" data-sim="canvas"></div>
      <div class="simulation-caption"><strong data-sim="result-title">Mesh and setup</strong><span data-sim="result-subtitle">Actual finite element mesh</span></div>
      <div class="simulation-camera" aria-label="Simulation camera"><button type="button" data-camera="iso">3D</button><button type="button" data-camera="front">Front</button><button type="button" data-camera="top">Top</button><button type="button" data-sim="fit">Fit</button></div>
      <div class="simulation-legend" data-sim="legend" hidden><strong data-sim="legend-unit"></strong><div class="simulation-scale"><div class="simulation-spectrum" data-sim="spectrum"></div><div data-sim="ticks"></div></div><span>Nodal field</span></div>
      <div class="simulation-empty" role="status" data-sim="empty">Choose a saved simulation case.</div>
      <div class="simulation-probe" data-sim="probe" hidden></div>
      <div class="simulation-hint">Drag to rotate · scroll to zoom · click to probe a node</div>
    </div>
    <div class="simulation-options">
      <label><input type="checkbox" data-sim="mesh"> Element edges</label><label><input type="checkbox" data-sim="boundary" checked> Loads &amp; supports</label>
      <label class="simulation-deformation">Deformation <input type="range" data-sim="deformation" min="0" max="100" step="1" value="0" disabled><output data-sim="scale">0×</output></label><button type="button" data-sim="auto-scale" disabled>Auto scale</button><button type="button" data-sim="true-scale" disabled>1×</button>
      <label><input type="checkbox" data-sim="animate" disabled> Animate shape</label>
    </div>
    <div class="simulation-metrics"><div><span>Surface nodal minimum</span><strong data-sim="min">—</strong></div><div><span>Surface nodal maximum</span><strong data-sim="max">—</strong></div><div><span>Surface nodes</span><strong data-sim="nodes">—</strong></div><div><span>Surface triangles</span><strong data-sim="triangles">—</strong></div></div>
    <section class="simulation-hotspot" data-sim="hotspot" aria-label="Stress peak assessment" role="status" hidden></section>
    <p class="simulation-status" data-sim="status" role="status"></p>
    <p class="simulation-validity" data-sim="validity"></p>
    <details class="simulation-details" data-sim="details" hidden><summary>Field provenance and display notes</summary><div data-sim="notes"></div></details>
  </article>`;
  $('spectrum').style.background='linear-gradient(to top,'+[0,.25,.5,.75,1].map(t=>'rgb('+colorScale(t).map(v=>Math.round(v*255)).join(',')+') '+(t*100)+'%').join(',')+')';

  async function get(url,signal) {
    const response=await fetch(url,{signal});
    const result=await response.json();
    if(!response.ok)throw new Error(result.error||'Simulation results could not be loaded.');
    return result;
  }
  const endpoint=()=>'/api/runs/'+encodeURIComponent(run)+'/simulation';
  function showHotspot() {
    const diagnostic=payload?.hotspot_diagnostic, host=$('hotspot');
    host.hidden=!diagnostic||!payload?.fields?.von_mises;
    host.replaceChildren();
    if(host.hidden)return;
    const unresolved=diagnostic.status==='UNRESOLVED_CLAMP_EDGE_CONCENTRATION';
    host.classList.toggle('simulation-hotspot-warning',unresolved);
    if(diagnostic.status==='UNAVAILABLE'){
      host.innerHTML='<strong>Stress peak assessment unavailable</strong><p>'+esc(diagnostic.reason||'No assessment was saved for this result.')+'</p>';
      return;
    }
    const clamp=diagnostic.nearest_rigid_clamp;
    host.innerHTML='<strong>'+(unresolved?'Stress peak near rigid clamp edge':'Stress peak location')+'</strong>'+
      '<p>Raw surface maximum '+esc(number(diagnostic.raw_peak_MPa))+' MPa at node '+esc(diagnostic.node_id)+
      ' · coordinates ('+esc((diagnostic.coordinates_mm||[]).map(number).join(', '))+') mm.</p>'+
      (clamp?'<p>Nearest rigid clamp '+esc(clamp.interface)+' · radius '+esc(number(clamp.radius_mm))+' mm · distance to edge '+esc(number(clamp.edge_distance_mm))+' mm.</p>':'')+
      (unresolved?'<p>'+esc(diagnostic.warning||'The abrupt rigid/free transition may cause mesh-sensitive stress. Review the fixture model and local convergence.')+'</p>':'')+
      '<p class="simulation-hotspot-note">The displayed maximum includes all surface nodes. This location check does not establish convergence.</p>';
  }
  function showProbe(item) {
    if(!item){$('probe').hidden=true;return;}
    $('probe').innerHTML='<strong>Node '+esc(item.node_id)+'</strong><span>Original position: '+esc((item.position||[]).map(number).join(', '))+' mm</span>'+
      (Number.isFinite(item.displacement_magnitude)?'<span>Displacement: '+esc(number(item.displacement_magnitude))+' mm</span>':'')+
      (Number.isFinite(item.von_mises)?'<span>von Mises: '+esc(number(item.von_mises))+' MPa</span>':'');
    $('probe').hidden=false;
  }
  function updateField() {
    if(!payload||!viewer)return;
    const renderedField=viewer.setField(field);
    if(FIELD_LABELS[renderedField])field=renderedField;
    $('field').value=field;
    $('result-title').textContent=FIELD_LABELS[field];
    const selected=payload.selected_frame;
    const selectedFrame=Array.isArray(payload.frames)?payload.frames.find((f,i)=>String(f.index??f.id??i)===String(selected)):null;
    $('result-subtitle').textContent=field==='mesh'?'Actual finite element mesh · undeformed geometry':String(selectedFrame?.label||'Saved solver field');
    const stats=field==='mesh'?null:scalarStatistics(payload,field);
    const valid=stats&&Number.isFinite(stats.min)&&Number.isFinite(stats.max);
    $('legend').hidden=!valid;
    $('min').textContent=valid?number(stats.min)+' '+stats.unit:'—';
    $('max').textContent=valid?number(stats.max)+' '+stats.unit:'—';
    $('min').title=valid?'Node '+stats.minNodeId:'';$('max').title=valid?'Node '+stats.maxNodeId:'';
    if(valid){
      $('legend-unit').textContent=stats.unit;
      $('ticks').innerHTML=Array.from({length:7},(_,i)=>'<span>'+esc(number(stats.max-(stats.max-stats.min)*i/6))+'</span>').join('');
    }
    $('scale').textContent=number(deformation)+'×';
  }
  function clearView(text='Loading simulation mesh…') {
    payload=null;$('empty').textContent=text;$('empty').hidden=false;$('probe').hidden=true;
    $('legend').hidden=true;$('min').textContent=$('max').textContent=$('nodes').textContent=$('triangles').textContent='—';
    $('deformation').disabled=true;$('animate').disabled=true;
    $('auto-scale').disabled=true;$('true-scale').disabled=true;
    for(const option of $('field').options)option.disabled=option.value!=='mesh';
    $('status').textContent='';$('validity').textContent='';$('details').hidden=true;
    $('hotspot').hidden=true;$('hotspot').replaceChildren();
    viewer?.setAnimation(false);
    // Dispose the previous run immediately, so no old field can remain beneath
    // a new run/case label while an asynchronous request is pending.
    viewer?.dispose();viewer=null;
    $('canvas').replaceChildren();
  }
  async function loadCase(selectedCase,selectedFrame='') {
    const requestedRun=run, token=++epoch;
    controller?.abort();controller=new AbortController();
    caseId=selectedCase;frame=selectedFrame;clearView();
    onCaseChange({run,caseId});
    $('case').value=caseId;
    try {
      const result=await get(endpoint()+'/'+encodeURIComponent(caseId)+(frame!==''?'?frame='+encodeURIComponent(frame):''),controller.signal);
      if(disposed||!active||requestedRun!==run||token!==epoch)return;
      payload=result;
      viewer=createSimulationViewer($('canvas'),{onProbe:showProbe});
      viewer.load(payload);viewer.setMesh(meshVisible);viewer.setBoundary(boundaryVisible);
      const fields=payload.fields||{};
      for(const option of $('field').options)option.disabled=option.value!=='mesh'&&!fields[option.value];
      if(!fieldChosen&&field==='mesh'&&(fields.von_mises||fields.displacement))field=fields.von_mises?'von_mises':'displacement';
      if(field!=='mesh'&&!fields[field])field='mesh';
      const hasDisplacement=!!fields.displacement;
      const magnitude=fields.displacement?.magnitude||[];
      const maxDisplacement=magnitude.reduce((a,b)=>Math.max(a,Number.isFinite(b)?b:0),0);
      const positions=payload.mesh?.vertices||[];
      let lo=[Infinity,Infinity,Infinity],hi=[-Infinity,-Infinity,-Infinity];
      for(let i=0;i<positions.length;i++){const j=i%3;lo[j]=Math.min(lo[j],positions[i]);hi[j]=Math.max(hi[j],positions[i]);}
      const span=Math.hypot(...hi.map((v,i)=>v-lo[i]));
      const suggested=maxDisplacement>0?Math.min(100000,Math.max(1,Math.round(0.12*span/maxDisplacement))):1;
      suggestedScale=suggested;
      $('deformation').max=String(Math.max(100,suggested*2));
      deformation=0;$('deformation').value='0';viewer.setDeformation(0);
      animated=false;$('animate').checked=false;
      $('deformation').disabled=!hasDisplacement;$('animate').disabled=!hasDisplacement;
      $('auto-scale').disabled=!hasDisplacement;$('true-scale').disabled=!hasDisplacement;
      $('deformation').title=hasDisplacement?'Display scale only; suggested visible scale '+suggested+'×':'No displacement field is saved.';
      const frames=payload.frames||[];
      $('frame-label').hidden=frames.length<2;
      $('frame').innerHTML=frames.map((f,i)=>'<option value="'+esc(f.index??f.id??i)+'">'+esc(f.label||'Frame '+(i+1))+'</option>').join('');
      $('frame').value=String(payload.selected_frame??'');
      const markerStep=payload.boundary?.step, resultStep=payload.frame?.step;
      const markerMismatch=markerStep!==undefined&&resultStep!==undefined&&markerStep!==resultStep;
      if(markerMismatch){boundaryVisible=false;$('boundary').checked=false;viewer.setBoundary(false);}
      $('nodes').textContent=number((payload.mesh?.node_ids||[]).length);
      $('triangles').textContent=number((payload.mesh?.triangles||[]).length/3);
      $('context').textContent='Run '+run+' · '+(cases.find(c=>c.id===caseId)?.label||caseId);
      $('empty').hidden=true;
      const available=Object.keys(fields).filter(k=>k==='displacement'||k==='von_mises');
      $('status').textContent=(available.length?'Showing saved solver fields. The range covers surface nodes, not interior or integration-point extrema. Deformation is a display scale; animation is a visual interpolation, not a transient analysis.':'Mesh preview only. No nodal stress or displacement field is saved for this case. Run the case in M8 to generate contours.')+' Green markers show constrained DOFs in the deck; orange arrows show point-force direction with symbolic lengths.'+(markerMismatch?' Setup markers refer to step '+markerStep+' and are hidden for this different result step.':'')+((payload.boundary?.distributed||[]).length?' Distributed/body loads are recorded in the field notes; point arrows do not represent them.':'');
      $('validity').textContent=String(payload.engineering_validity||payload.case?.engineering_validity||'Visualisation does not establish engineering acceptance. Check the case setup, convergence and engineering review.');
      const notes=[...(payload.warnings||[]), ...(payload.provenance?[JSON.stringify(payload.provenance,null,2)]:[])];
      $('details').hidden=!notes.length;$('notes').innerHTML=notes.map(n=>'<pre>'+esc(typeof n==='string'?n:JSON.stringify(n,null,2))+'</pre>').join('');
      showHotspot();updateField();viewer.resize();
    } catch(error) {
      if(error.name==='AbortError'||disposed||token!==epoch)return;
      clearView(error.message);
    }
  }
  async function refresh() {
    if(!active||!run||disposed)return;
    const requestedRun=run, token=++epoch;
    controller?.abort();controller=new AbortController();
    clearView('Loading saved simulation cases…');
    try {
      const result=await get(endpoint(),controller.signal);
      if(disposed||!active||token!==epoch||requestedRun!==run)return;
      cases=result.cases||[];
      $('case').innerHTML=cases.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.label||c.id)+(c.has_results?' · results':' · mesh')+'</option>').join('');
      $('case').disabled=!cases.length;
      if(!cases.length){clearView('No simulation mesh has been prepared for this run. Prepare M8 first.');return;}
      const selected=cases.find(c=>c.id===caseId)||cases.find(c=>c.has_results)||cases[0];
      await loadCase(selected.id);
    } catch(error) {
      if(error.name!=='AbortError'&&token===epoch&&!disposed)clearView(error.message);
    }
  }
  function setContext(context) {
    const nextRun=context.run||'',nextStage=context.stage||null,nextActive=!!(nextRun&&['M8','M9'].includes(nextStage));
    const changed=nextRun!==run;
    run=nextRun;stage=nextStage;host.hidden=!nextActive;
    if(changed){caseId='';field='mesh';fieldChosen=false;clearView();}
    if(!nextActive){active=false;epoch++;controller?.abort();viewer?.setAnimation(false);return;}
    const entering=!active;active=true;
    // Re-entering from another stage can follow a CAD/deck change. Revalidate
    // the saved mesh and field provenance rather than resurrecting an old view.
    if(changed||entering)refresh();
    else viewer?.resize();
  }
  const click=event=>{
    const camera=event.target.closest('[data-camera]');
    if(camera){event.stopPropagation();viewer?.setView(camera.dataset.camera);return;}
    const button=event.target.closest('button[data-sim]');
    if(!button)return;event.stopPropagation();
    if(button.dataset.sim==='refresh')refresh();
    if(button.dataset.sim==='fit')viewer?.fit();
    if(['auto-scale','true-scale'].includes(button.dataset.sim)&&!button.disabled){deformation=button.dataset.sim==='auto-scale'?suggestedScale:1;$('deformation').value=String(deformation);viewer?.setDeformation(deformation);$('scale').textContent=number(deformation)+'×';}
  };
  const change=event=>{
    const name=event.target.dataset.sim;
    if(name==='case')loadCase(event.target.value);
    else if(name==='frame')loadCase(caseId,event.target.value);
    else if(name==='field'){field=event.target.value;fieldChosen=true;updateField();}
    else if(name==='mesh'){meshVisible=event.target.checked;viewer?.setMesh(meshVisible);}
    else if(name==='boundary'){boundaryVisible=event.target.checked;viewer?.setBoundary(boundaryVisible);}
    else if(name==='animate'){animated=event.target.checked;if(animated&&deformation===0){deformation=suggestedScale;$('deformation').value=String(deformation);viewer?.setDeformation(deformation);$('scale').textContent=number(deformation)+'×';}viewer?.setAnimation(animated);}
  };
  const input=event=>{if(event.target.dataset.sim==='deformation'){deformation=Number(event.target.value);viewer?.setDeformation(deformation);$('scale').textContent=number(deformation)+'×';}};
  host.addEventListener('click',click);host.addEventListener('change',change);host.addEventListener('input',input);
  function destroy(){disposed=true;epoch++;controller?.abort();viewer?.dispose();host.removeEventListener('click',click);host.removeEventListener('change',change);host.removeEventListener('input',input);}
  return {setContext,refresh,destroy};
}
