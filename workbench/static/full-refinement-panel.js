const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=value=>Number.isFinite(value)?Number(value).toLocaleString(undefined,{maximumSignificantDigits:5}):'—';
const percent=value=>Number.isFinite(value)?fmt(value*100)+'%':'—';
const statusTone=value=>value==='CONVERGED'||value==='COMPLETED'?'good':value==='FAILED'?'bad':'warn';
const pill=value=>'<span class="fr-pill '+statusTone(value)+'">'+esc(String(value||'NOT_AVAILABLE').replaceAll('_',' '))+'</span>';
const METRICS={max_displacement_mm:{label:'Maximum displacement',unit:'mm'},von_mises_p99_MPa:{label:'von Mises p99',unit:'MPa'},max_von_mises_MPa:{label:'Peak von Mises',unit:'MPa'}};

export function createFullRefinementPanel(host){
  let run='',stage=null,active=false,disposed=false,epoch=0,controller=null,timer=null,data=null;
  const $=name=>host.querySelector('[data-full-refinement="'+name+'"]');
  host.innerHTML=`<section class="full-refinement" aria-label="Full CalculiX mesh refinement evidence">
    <header class="fr-heading"><div><span class="fr-eyebrow">FULL CALCULIX RUNS</span><h3>Mesh refinement evidence</h3><p data-full-refinement="context">Full solver results linked to this source run.</p></div><button type="button" data-full-refinement="refresh">Refresh refinement</button></header>
    <div class="fr-summary"><span data-full-refinement="status"></span><span data-full-refinement="scope">Full CalculiX · linked meshes · 5% change on two successive refinements</span><a class="button" data-full-refinement="latest" hidden>View latest stress and deformation</a></div>
    <p data-full-refinement="notice" class="fr-note" role="status">Loading full refinement evidence…</p>
    <details><summary>Refinement chart and mesh comparisons</summary><div data-full-refinement="content" hidden>
      <p data-full-refinement="reason" class="fr-reason"></p>
      <div class="fr-metrics"><label>Plot response<select data-full-refinement="metric"><option value="max_displacement_mm">Maximum displacement · mm</option><option value="von_mises_p99_MPa">von Mises p99 · MPa</option><option value="max_von_mises_MPa">Peak von Mises · MPa</option></select></label></div>
      <div data-full-refinement="chart" class="fr-chart"></div>
      <div class="fr-table" data-full-refinement="levels"></div>
      <h4>Successive mesh comparisons</h4><div class="fr-table" data-full-refinement="comparisons"></div>
      <p class="fr-caveat">Ranges describe surface nodal fields. Numerical refinement does not validate the material, fixtures, geometry, contact or physical performance. Original SOP mesh deviations are retained for each level.</p>
    </div></details>
  </section>`;
  function endpoint(){return '/api/runs/'+encodeURIComponent(run)+'/full-refinement';}
  function valid(token,selectedRun){return !disposed&&active&&token===epoch&&selectedRun===run;}
  function message(value){$('notice').textContent=value;$('notice').hidden=!value;}
  function drawChart(report){
    const name=$('metric').value,metric=METRICS[name],levels=(report.levels||[]).filter(level=>Number.isFinite(level.metrics?.[name]));
    if(levels.length<2){$('chart').innerHTML='<p class="fr-note">At least two completed linked runs with this response are needed to plot a trend.</p>';return;}
    const w=620,h=220,l=80,r=26,t=22,b=46,values=levels.map(level=>level.metrics[name]),lo=Math.min(...values),hi=Math.max(...values),range=hi-lo||Math.max(Math.abs(hi),1),minSize=Math.min(...levels.map(level=>level.mesh_size_mm).filter(Number.isFinite)),maxSize=Math.max(...levels.map(level=>level.mesh_size_mm).filter(Number.isFinite));
    const x=(level,index)=>Number.isFinite(level.mesh_size_mm)?l+(maxSize-level.mesh_size_mm)/(maxSize-minSize||1)*(w-l-r):l+index/(levels.length-1)*(w-l-r),y=value=>t+(hi-value)/range*(h-t-b);
    const points=levels.map((level,index)=>x(level,index)+','+y(level.metrics[name])).join(' ');
    $('chart').innerHTML='<svg viewBox="0 0 '+w+' '+h+'" role="img" aria-label="'+esc(metric.label)+' for each completed linked full CalculiX mesh"><title>'+esc(metric.label)+' across linked full CalculiX meshes</title><path class="fr-axis" d="M'+l+' '+t+'V'+(h-b)+'H'+(w-r)+'"/><text x="7" y="'+(t+4)+'">'+esc(fmt(hi))+' '+metric.unit+'</text><text x="7" y="'+(h-b)+'">'+esc(fmt(lo))+' '+metric.unit+'</text><polyline points="'+points+'"/>'+levels.map((level,index)=>'<circle cx="'+x(level,index)+'" cy="'+y(level.metrics[name])+'" r="4"><title>'+esc((level.mesh_size_mm??'Unknown')+' mm · '+fmt(level.metrics[name])+' '+metric.unit+' · '+fmt(level.node_count)+' nodes')+'</title></circle><text text-anchor="middle" x="'+x(level,index)+'" y="'+(h-b+18)+'">'+esc(Number.isFinite(level.mesh_size_mm)?fmt(level.mesh_size_mm)+' mm':'Level '+(level.index??index+1))+'</text>').join('')+'<text text-anchor="middle" x="'+((l+w-r)/2)+'" y="'+(h-5)+'">Successively refined linked meshes</text></svg>';
  }
  function render(){
    const report=data?.report||data;
    if(!report||typeof report!=='object'){$('content').hidden=true;$('status').innerHTML=pill('NOT_AVAILABLE');message('No full CalculiX refinement evidence is available for this source run.');return;}
    const state=report.status||report.job?.status||'NOT_AVAILABLE';$('status').innerHTML=pill(state);$('content').hidden=false;message(state==='RUNNING'?(report.phase||'CalculiX refinement is running.'):'');
    $('context').textContent='Source run '+(report.source_run||run)+' · case '+(report.case_id||'NOT_AVAILABLE');
    $('reason').textContent=(report.reason||'All listed responses remain visible, including peak von Mises stress.')+(report.levels?.at(-1)?.sop_deviations?.length?' Latest mesh SOP: '+report.levels.at(-1).sop_deviations.join('; '):'');
    drawChart(report);
    const levels=Array.isArray(report.levels)?report.levels:[];
    const latest=levels.at(-1);$('latest').hidden=!latest?.run_id;
    if(latest?.run_id)$('latest').href='/?run='+encodeURIComponent(latest.run_id)+'&stage=M9';
    $('levels').innerHTML=levels.length?'<table><thead><tr><th>Level</th><th>Mesh (mm)</th><th>Nodes</th><th>Elements</th><th>Max displacement (mm)</th><th>von Mises p99 (MPa)</th><th>Peak von Mises (MPa)</th><th>Full run</th></tr></thead><tbody>'+levels.map(level=>'<tr><th>'+esc(level.index??'—')+'</th><td>'+esc(fmt(level.mesh_size_mm))+'</td><td>'+esc(fmt(level.node_count))+'</td><td>'+esc(fmt(level.element_count))+'</td><td>'+esc(fmt(level.metrics?.max_displacement_mm))+'</td><td>'+esc(fmt(level.metrics?.von_mises_p99_MPa))+'</td><td>'+esc(fmt(level.metrics?.max_von_mises_MPa))+'</td><td>'+((level.run_id)?'<a class="fr-link" href="/?run='+encodeURIComponent(level.run_id)+'&amp;stage=M9" aria-label="Open linked CalculiX results run '+esc(level.run_id)+'">Open linked M9 / FRD</a>':pill('NOT_AVAILABLE'))+'</td></tr>').join('')+'</tbody></table>':'<p class="fr-note">No completed mesh levels have been recorded.</p>';
    const comparisons=Array.isArray(report.comparisons)?report.comparisons:[];
    $('comparisons').innerHTML=comparisons.length?'<table><thead><tr><th>Levels</th><th>Verified refinement</th><th>Displacement change</th><th>von Mises p99 change</th><th>Peak von Mises change</th><th>Within 5%</th><th>Reason</th></tr></thead><tbody>'+comparisons.map(item=>'<tr><th>'+(esc(item.from_level??'—')+' → '+esc(item.to_level??'—'))+'</th><td>'+pill(item.effective_refinement===true?'REFINED':item.effective_refinement===false?'NOT_REFINED':'NOT_AVAILABLE')+'</td><td>'+esc(percent(item.relative_changes?.max_displacement_mm))+'</td><td>'+esc(percent(item.relative_changes?.von_mises_p99_MPa))+'</td><td>'+esc(percent(item.relative_changes?.max_von_mises_MPa))+'</td><td>'+pill(item.within_tolerance===true?'WITHIN_TOLERANCE':item.within_tolerance===false?'EXCEEDS_TOLERANCE':'NOT_AVAILABLE')+'</td><td>'+esc(item.reason||'—')+'</td></tr>').join('')+'</tbody></table>':'<p class="fr-note">No successive comparisons are available yet. Convergence is not established.</p>';
  }
  async function refresh(){
    if(!active||!run||disposed)return;
    clearTimeout(timer);
    const token=epoch,selectedRun=run;
    try{const response=await fetch(endpoint(),{signal:controller?.signal}),result=await response.json();if(!response.ok)throw new Error(result.error||'Could not load full refinement evidence.');if(!valid(token,selectedRun))return;data=result;render();const status=(data.report||data).status;if(status==='RUNNING')timer=setTimeout(refresh,3000);}
    catch(error){if(error.name!=='AbortError'&&valid(token,selectedRun))message(error.message);}
  }
  function setContext(context){
    if(disposed)return;
    const nextRun=context.run||'',nextStage=context.stage||null,nextActive=!!(nextRun&&['M8','M9'].includes(nextStage));
    if(nextRun===run&&nextStage===stage&&nextActive===active)return;
    epoch++;controller?.abort();controller=new AbortController();clearTimeout(timer);run=nextRun;stage=nextStage;active=nextActive;data=null;host.hidden=!active;
    if(active){message('Loading full CalculiX refinement evidence…');$('status').innerHTML=pill('NOT_AVAILABLE');$('content').hidden=true;refresh();}
  }
  const click=event=>{const button=event.target.closest('button[data-full-refinement="refresh"]');if(button&&host.contains(button)){event.preventDefault();refresh();}};
  const change=event=>{if(event.target.dataset.fullRefinement==='metric'&&data)render();};
  host.addEventListener('click',click);host.addEventListener('change',change);
  function destroy(){disposed=true;epoch++;controller?.abort();clearTimeout(timer);host.removeEventListener('click',click);host.removeEventListener('change',change);}
  return {setContext,refresh,destroy};
}
