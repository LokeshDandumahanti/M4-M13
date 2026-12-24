const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=value=>Number.isFinite(value)?Number(value).toLocaleString(undefined,{maximumSignificantDigits:5}):'—';
const pct=value=>Number.isFinite(value)?fmt(value*100)+'%':'—';
const vector=value=>Array.isArray(value)?value.map(fmt).join(', '):'—';
const METRICS={stress_p99_5_MPa:'Stress p99.5 · MPa',kx_kN_mm:'X stiffness · kN/mm',kz_kN_mm:'Z stiffness · kN/mm',frequency_Hz:'First frequency · Hz'};
const tone=status=>/^(PASS|COMPLETED|WITHIN_TOLERANCE|COMPARABLE|CURRENT|AGREES)$/.test(status)?'good':/FAIL|DIFFERS|EXCEEDED/.test(status)?'bad':'warn';
const pill=status=>'<span class="pill '+tone(String(status))+'">'+esc(String(status||'NOT_AVAILABLE').replaceAll('_',' '))+'</span>';

export function createVerificationTools(host){
  let run='',stage=null,caseId='',active=false,disposed=false,caseControlled=false,epoch=0,controller=null;
  let numerical=null,exchange=null,cases=[],timer=null,posting=false;
  const drafts=new Map();
  const $=key=>host.querySelector('[data-verification="'+key+'"]');
  const key=()=>run+'\u0000'+caseId;
  host.innerHTML=`<section class="verification-tools" aria-label="Numerical verification and solver comparison">
    <header class="vt-heading"><div><span class="vt-eyebrow">SOLUTION VERIFICATION</span><h3>Check the numbers behind the picture</h3><p data-verification="context">Choose a simulation case.</p></div><button type="button" data-verification="refresh">Refresh checks</button></header>
      <div class="vt-case"><label data-verification="case-label">Verification case <select data-verification="case" aria-label="Verification load case"></select></label><span class="vt-local">Local calculation and file exchange</span></div>
    <p data-verification="notice" class="vt-notice" role="status" hidden></p>
    <div class="vt-grid">
      <details class="vt-card" open><summary>Reaction balance <span data-verification="reaction-status"></span></summary><div data-verification="reaction"><p>Reading saved reaction evidence…</p></div></details>
      <details class="vt-card" open><summary>Mesh convergence <span data-verification="convergence-status"></span></summary>
        <p>Compare the same screening responses on three mesh sizes. This is a linear screening study and does not approve the production CAE model.</p>
        <p data-verification="capability" class="vt-note"></p>
        <div class="vt-inputs"><label>Mesh sizes, coarse to fine (mm)<input data-verification="sizes" value="12, 10, 9" inputmode="decimal" aria-label="Three mesh sizes in millimetres"></label><label>Allowed change (%)<input type="number" data-verification="tolerance" value="5" min="0.1" max="50" step="0.1"></label><label>Maximum nodes per level<input type="number" data-verification="node-limit" value="6000" min="100" max="6000" step="100"></label></div>
        <label class="vt-check"><input type="checkbox" data-verification="confirm"> Run a bounded CPU screening study (512 MB budget, 120 seconds). Results remain screening evidence.</label>
        <div class="vt-actions"><button type="button" data-verification="start">Run refinement study</button><button type="button" data-verification="cancel" disabled>Cancel study</button></div>
        <p data-verification="job" role="status" class="vt-note"></p>
        <div data-verification="convergence-report" hidden><label class="vt-chart-label">Plot response<select data-verification="metric">${Object.entries(METRICS).map(([value,label])=>'<option value="'+value+'">'+label+'</option>').join('')}</select></label><div data-verification="chart" class="vt-chart"></div><div data-verification="levels"></div><p data-verification="conclusion"></p></div>
      </details>
    </div>
    <details class="vt-card vt-exchange"><summary>Independent solver comparison <span data-verification="exchange-status"></span></summary>
      <p>Export the exact case definition for a second solver. Import its structured results with the source fingerprint, setup and measurement basis. Comparisons stay separate from engineering approval.</p>
      <div class="vt-actions"><button type="button" data-verification="export">Prepare case bundle</button><button type="button" data-verification="template">Download result template</button><span data-verification="exports"></span></div>
      <div class="vt-inputs"><label>Read result JSON from this computer<input type="file" data-verification="file" accept=".json,application/json"></label></div>
      <label class="vt-json-label">Second-solver result JSON<textarea data-verification="json" rows="8" spellcheck="false" placeholder="Load a result JSON file, or paste the completed template."></textarea></label>
      <button type="button" data-verification="import">Validate and compare results</button>
      <div data-verification="comparisons"></div><ul data-verification="open-checks" class="vt-open-checks"></ul>
    </details>
    <details class="vt-card"><summary>Two-solver verification benchmark <span data-verification="benchmark-status"></span></summary>
      <p>Run a small reference problem through the independent local finite-element implementation and CalculiX. This checks the solver interface; it does not validate this part or its fixture.</p>
      <button type="button" data-verification="benchmark">Run reference comparison</button><div data-verification="benchmark-report"></div>
    </details>
  </section>`;

  const endpoint=kind=>'/api/runs/'+encodeURIComponent(run)+'/'+kind+'/'+encodeURIComponent(caseId);
  function valid(token,selectedRun=run,selectedCase=caseId){return !disposed&&active&&token===epoch&&run===selectedRun&&caseId===selectedCase;}
  function notify(text,error=false){$('notice').textContent=text;$('notice').hidden=!text;$('notice').classList.toggle('vt-error',error);}
  function remember(){if(run&&caseId)drafts.set(key(),{sizes:$('sizes').value,tolerance:$('tolerance').value,nodes:$('node-limit').value,json:$('json').value,confirm:$('confirm').checked,metric:$('metric').value});}
  function restore(){const d=drafts.get(key());$('sizes').value=d?.sizes??'12, 10, 9';$('tolerance').value=d?.tolerance??'5';$('node-limit').value=d?.nodes??'6000';$('json').value=d?.json??'';$('confirm').checked=d?.confirm??false;$('metric').value=d?.metric??'stress_p99_5_MPa';}
  async function request(url,body,signal){const response=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal}:{signal});const data=await response.json();if(!response.ok)throw new Error(data.error||'Verification request failed.');return data;}
  function updateButtons(){const running=numerical?.convergence?.job?.status==='RUNNING'||numerical?.convergence?.status==='RUNNING';const supported=numerical?.convergence?.capability?.supported===true;
    $('start').disabled=!active||posting||running||!supported||!$('confirm').checked;
    $('cancel').disabled=!active||posting||!running;
    for(const action of ['export','import','benchmark'])$(action).disabled=!active||posting||!caseId;
    $('template').disabled=!exchange?.import_template||posting;
    $('case').disabled=posting||!cases.length||caseControlled;
  }
  function chart(){
    const report=numerical?.convergence?.report,metric=$('metric').value;
    const levels=(report?.levels||[]).filter(l=>Number.isFinite(l.mesh_size_mm)&&Number.isFinite(l.metrics?.[metric]));
    if(levels.length<2){$('chart').innerHTML='<p class="vt-note">At least two completed mesh levels are needed for a trend.</p>';return;}
    const width=640,height=220,left=72,right=24,top=22,bottom=48;
    const xs=levels.map(l=>l.mesh_size_mm),ys=levels.map(l=>l.metrics[metric]);
    const xmin=Math.min(...xs),xmax=Math.max(...xs),ymin=Math.min(...ys),ymax=Math.max(...ys);
    const x=v=>left+(xmax-v)/(xmax-xmin||1)*(width-left-right),y=v=>top+(ymax-v)/(ymax-ymin||Math.max(Math.abs(ymax),1))*(height-top-bottom);
    const points=levels.map(l=>x(l.mesh_size_mm)+','+y(l.metrics[metric])).join(' ');
    $('chart').innerHTML='<svg viewBox="0 0 '+width+' '+height+'" role="img" aria-label="'+esc(METRICS[metric])+' against successively finer mesh sizes"><title>'+esc(METRICS[metric])+' convergence trend</title><path class="vt-axis" d="M'+left+' '+top+'V'+(height-bottom)+'H'+(width-right)+'"/><text x="8" y="'+(top+5)+'">'+esc(fmt(ymax))+'</text><text x="8" y="'+(height-bottom)+'">'+esc(fmt(ymin))+'</text><polyline points="'+points+'"/>'+levels.map(l=>'<circle cx="'+x(l.mesh_size_mm)+'" cy="'+y(l.metrics[metric])+'" r="4"><title>'+esc(l.mesh_size_mm+' mm: '+fmt(l.metrics[metric]))+'</title></circle><text text-anchor="middle" x="'+x(l.mesh_size_mm)+'" y="'+(height-bottom+18)+'">'+esc(fmt(l.mesh_size_mm))+'</text>').join('')+'<text text-anchor="middle" x="'+((left+width-right)/2)+'" y="'+(height-6)+'">Mesh size (mm) · coarse → fine</text></svg>';
  }
  function reactionChart(result){
    if(!Array.isArray(result.applied_N)||!Array.isArray(result.reaction_N)||result.applied_N.length!==3||result.reaction_N.length!==3||![...result.applied_N,...result.reaction_N].every(Number.isFinite))return '';
    const values=[...result.applied_N,...result.reaction_N],limit=Math.max(...values.map(Math.abs),1e-9),center=154,span=120;
    return '<div class="vt-reaction-visual"><p class="vt-note">Signed force vectors by global axis · N</p><svg viewBox="0 0 330 118" role="img" aria-label="Applied and support reaction force components by axis, signed against the center line"><title>Applied and support reaction force components in newtons</title><line class="vt-axis" x1="'+center+'" x2="'+center+'" y1="18" y2="108"/><text x="8" y="13">Applied</text><text x="64" y="13">Reaction</text>'+['X','Y','Z'].map((axis,i)=>{const y=25+i*29,a=result.applied_N[i],r=result.reaction_N[i],bar=(v,yy,klass)=>'<rect class="vt-force '+klass+'" x="'+(v<0?center-span*Math.abs(v)/limit:center)+'" y="'+yy+'" width="'+(span*Math.abs(v)/limit)+'" height="9"><title>'+esc(axis+' '+(klass==='vt-applied'?'applied':'support reaction')+': '+fmt(v)+' N')+'</title></rect>';return '<text x="8" y="'+(y+8)+'">'+axis+'</text>'+bar(a,y,'vt-applied')+bar(r,y+11,'vt-support')+'<text x="282" y="'+(y+8)+'">'+esc(fmt(a))+'</text><text x="282" y="'+(y+19)+'">'+esc(fmt(r))+'</text>';}).join('')+'</svg><div class="vt-legend"><span class="vt-applied-key">Applied</span><span class="vt-support-key">Support reaction</span></div></div>';
  }
  function benchmarkChart(report){
    const metrics=report.metrics;
    if(!Array.isArray(metrics)||!metrics.length)return '';
    const groups=new Map();
    for(const item of metrics){if(!Number.isFinite(item.absolute_difference)||!Number.isFinite(item.allowed_difference)||item.allowed_difference<=0)continue;const name=item.metric==='nodal_von_mises'?'Von Mises':item.metric.replace(/^displacement_/,'Displacement ');const current=groups.get(name)||{ratio:0,unit:item.unit};current.ratio=Math.max(current.ratio,item.absolute_difference/item.allowed_difference);groups.set(name,current);}
    if(!groups.size)return '';
    const entries=[...groups],scale=Math.max(1.15,...entries.map(([,v])=>v.ratio)),x0=116,span=200,row=26,height=30+entries.length*row,threshold=x0+span/scale;
    const passed=metrics.filter(item=>item.agrees===true).length;
    return '<div class="vt-benchmark-visual"><strong>'+passed+' of '+metrics.length+' reported checks agreed</strong><p class="vt-note">Largest difference per quantity, divided by its numerical allowance. The line marks the allowance.</p><svg viewBox="0 0 370 '+height+'" role="img" aria-label="Reference-case maximum solver difference divided by the numerical allowance for each quantity"><title>Independent solver differences relative to numerical allowances</title><line class="vt-limit" x1="'+threshold+'" x2="'+threshold+'" y1="17" y2="'+(height-5)+'"/><text x="'+(threshold+3)+'" y="12">allowance</text>'+entries.map(([name,value],index)=>{const y=27+index*row,w=Math.min(value.ratio,scale)/scale*span;return '<text x="2" y="'+(y+10)+'">'+esc(name)+'</text><rect class="vt-ratio-bar'+(value.ratio>1?' exceeded':'')+'" x="'+x0+'" y="'+y+'" width="'+w+'" height="13"><title>'+esc(name+': maximum difference '+fmt(value.ratio)+' times the allowed difference')+'</title></rect><text x="'+(x0+span+6)+'" y="'+(y+10)+'">'+esc(fmt(value.ratio))+'×</text>';}).join('')+'</svg><span class="vt-note">Reference problem only · not this bracket’s validation.</span></div>';
  }
  function renderNumerical(){
    const r=numerical?.reaction_balance||{};$('reaction-status').innerHTML=pill(r.status);
    $('reaction').innerHTML='<p>'+esc(r.reason||'No current reaction result is available.')+'</p>'+(Array.isArray(r.applied_N)?'<dl class="vt-vectors"><div><dt>Applied force (N)</dt><dd>'+esc(vector(r.applied_N))+'</dd></div><div><dt>Support reactions (N)</dt><dd>'+esc(vector(r.reaction_N))+'</dd></div><div><dt>Residual (N)</dt><dd>'+esc(vector(r.residual_N))+'</dd></div><div><dt>Relative imbalance</dt><dd>'+esc(pct(r.relative_error))+'</dd></div></dl>'+reactionChart(r):'')+(r.assumptions?.length?'<ul>'+r.assumptions.map(a=>'<li>'+esc(a)+'</li>').join('')+'</ul>':'');
    const c=numerical?.convergence||{},job=c.job||{};
    $('convergence-status').innerHTML=pill(c.status||job.status||'NOT_RUN');
    $('capability').textContent=c.capability?.reason||'Reading supported screening-case information…';
    const progress=job.progress?.message||(Number.isFinite(job.levels_completed)?job.levels_completed+' of 3 levels completed':'');
    $('job').textContent=[job.status,job.phase||job.message,job.reason||job.error,progress].filter(Boolean).join(' · ');
    const report=c.report;$('convergence-report').hidden=!report;
    if(report){
      $('levels').innerHTML='<div class="table-wrap"><table><thead><tr><th>Mesh (mm)</th><th>Nodes</th><th>Elements</th><th>'+esc(METRICS[$('metric').value])+'</th></tr></thead><tbody>'+(report.levels||[]).map(l=>'<tr><td>'+esc(fmt(l.mesh_size_mm))+'</td><td>'+esc(fmt(l.node_count))+'</td><td>'+esc(fmt(l.element_count))+'</td><td>'+esc(fmt(l.metrics?.[$('metric').value]))+'</td></tr>').join('')+'</tbody></table></div>';
      $('conclusion').textContent=(c.current===false?'Saved study is stale. ':'')+(report.converged?'The reported screening responses met the selected change tolerance.':'The study has not established convergence at the selected tolerance.')+' This is screening evidence, not engineering approval.';
      chart();
    }
  }
  function renderExchange(){
    const comparisons=exchange?.comparisons||[];$('exchange-status').innerHTML=pill(comparisons[0]?.currency||'NOT_RUN');
    $('exports').innerHTML=(exchange?.exports||[]).map(item=>{
      const path=item.file||item.bundle_file;if(!path)return '';
      return '<a class="button" href="/api/runs/'+encodeURIComponent(run)+'/files/'+path.split('/').map(encodeURIComponent).join('/')+'">Download case bundle</a>';
    }).join(' ');
    $('comparisons').innerHTML=comparisons.map(c=>'<article class="vt-comparison"><h4>'+esc(c.provider||c.solver||c.id||'Imported comparison')+' '+pill(c.currency||'UNVERIFIED')+'</h4><p>'+pill(c.comparison_status||'NOT_COMPARABLE')+'</p><div class="table-wrap"><table><thead><tr><th>Metric</th><th>Local</th><th>Second solver</th><th>Difference</th><th>Allowed</th><th>Unit</th><th>Comparison</th></tr></thead><tbody>'+(c.metrics||[]).map(m=>'<tr><th>'+esc(m.name)+'</th><td>'+esc(fmt(m.local_value))+'</td><td>'+esc(fmt(m.external_value))+'</td><td>'+esc(fmt(m.absolute_difference))+'</td><td>'+esc(fmt(m.allowed_difference))+'</td><td>'+esc(m.unit)+'</td><td>'+pill(m.status)+' '+esc(m.reason||'')+'</td></tr>').join('')+'</tbody></table></div>'+(c.open_checks?.length?'<ul>'+c.open_checks.map(n=>'<li>'+esc(n)+'</li>').join('')+'</ul>':'')+'</article>').join('')||'<p class="vt-note">No independent result comparison has been imported for this case.</p>';
    $('open-checks').innerHTML=(exchange?.open_checks||[]).map(x=>'<li>'+esc(typeof x==='string'?x:JSON.stringify(x))+'</li>').join('');
    const benchmark=exchange?.benchmark||{};$('benchmark-status').innerHTML=pill(benchmark.status||'NOT_RUN');
    const report=benchmark.report||((benchmark.metrics||benchmark.comparisons)?benchmark:null);
    $('benchmark-report').innerHTML=report?benchmarkChart(report)+(report.metrics?.length?'<div class="table-wrap"><table><thead><tr><th>Quantity</th><th>Node</th><th>Independent Python/SciPy</th><th>CalculiX</th><th>Difference</th><th>Allowed</th><th>Result</th></tr></thead><tbody>'+report.metrics.map(m=>'<tr><th>'+esc(m.metric)+'</th><td>'+esc(fmt(m.node_id))+'</td><td>'+esc(fmt(m.scipy))+' '+esc(m.unit)+'</td><td>'+esc(fmt(m.calculix))+' '+esc(m.unit)+'</td><td>'+esc(fmt(m.absolute_difference))+'</td><td>'+esc(fmt(m.allowed_difference))+'</td><td>'+pill(m.agrees?'AGREES':'DIFFERS')+'</td></tr>').join('')+'</tbody></table></div>':'<pre>'+esc(JSON.stringify(report,null,2))+'</pre>')+(report.limitations?.length?'<ul>'+report.limitations.map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul>':''):((benchmark.reason||benchmark.error)?'<p>'+esc(benchmark.reason||benchmark.error)+'</p>':'');
  }
  function reset(){numerical=exchange=null;$('reaction-status').innerHTML=pill('NOT_AVAILABLE');$('convergence-status').innerHTML=pill('NOT_RUN');$('reaction').textContent='Loading this case’s recorded evidence…';$('capability').textContent='';$('job').textContent='';$('convergence-report').hidden=true;$('comparisons').innerHTML='';$('exports').innerHTML='';$('open-checks').innerHTML='';$('benchmark-report').innerHTML='';notify('');updateButtons();}
  function schedule(){clearTimeout(timer);if(active&&!disposed&&(numerical?.convergence?.job?.status==='RUNNING'||numerical?.convergence?.status==='RUNNING'))timer=setTimeout(refresh,2500);}
  async function refresh(){
    if(!active||!run||!caseId||disposed)return;
    const token=epoch,selectedRun=run,selectedCase=caseId;
    try{
      const [n,e]=await Promise.all([request(endpoint('numerical-verification'),null,controller?.signal),request(endpoint('solver-exchange'),null,controller?.signal)]);
      if(!valid(token,selectedRun,selectedCase))return;numerical=n;exchange=e;
      const serverSizes=n.convergence?.capability?.defaults?.mesh_sizes_mm;
      if(!drafts.has(key())&&Array.isArray(serverSizes)&&serverSizes.length===3)$('sizes').value=serverSizes.join(', ');
      renderNumerical();renderExchange();updateButtons();schedule();
    }catch(error){if(error.name!=='AbortError'&&valid(token,selectedRun,selectedCase))notify(error.message,true);}
  }
  async function choose(next){remember();caseId=next;epoch++;controller?.abort();controller=new AbortController();posting=false;reset();restore();$('case').value=caseId;$('context').textContent='Run '+run+' · '+(cases.find(c=>c.id===caseId)?.label||caseId);await refresh();}
  async function setContext(context){
    if(disposed)return;
    const nextRun=context.run||'',nextStage=context.stage||null,nextActive=!!(nextRun&&['M8','M9'].includes(nextStage));
    caseControlled=typeof context.caseId==='string'&&!!context.caseId;
    if(nextRun===run&&nextActive===active){stage=nextStage;if(nextActive&&caseControlled&&context.caseId!==caseId)await choose(context.caseId);updateButtons();return;}
    remember();epoch++;controller?.abort();controller=new AbortController();clearTimeout(timer);
    const changed=run!==nextRun;run=nextRun;stage=nextStage;active=nextActive;posting=false;host.hidden=!active;
    if(changed){caseId='';cases=[];reset();}
    if(!active){updateButtons();return;}
    const token=epoch,selectedRun=run;
    try{
      const result=await request('/api/runs/'+encodeURIComponent(run)+'/simulation',null,controller.signal);
      if(!valid(token,selectedRun,caseId))return;
      cases=result.cases||[];$('case').innerHTML=cases.map(c=>'<option value="'+esc(c.id)+'">'+esc(c.label||c.id)+'</option>').join('');
      if(!cases.length){notify('Prepare an M8 simulation case before using these checks.');updateButtons();return;}
      const wanted=(caseControlled&&cases.find(c=>c.id===context.caseId))||cases.find(c=>c.id===caseId)||cases[0];
      if(caseControlled&&!cases.some(c=>c.id===context.caseId)){caseId='';reset();notify('The viewer-selected case is not available for this run.');updateButtons();return;}
      await choose(wanted.id);
    }catch(error){if(error.name!=='AbortError'&&valid(token,selectedRun,caseId))notify(error.message,true);}
  }
  async function mutate(kind,body){
    if(posting||!active||!caseId)return;
    const token=epoch,selectedRun=run,selectedCase=caseId;
    posting=true;notify('');updateButtons();
    try{const result=await request(endpoint(kind),body,controller?.signal);if(!valid(token,selectedRun,selectedCase))return;if(body.action==='export')notify('Case bundle prepared locally. Use the download link below.');else notify('Request completed. Saved evidence has been refreshed.');await refresh();return result;}
    catch(error){if(valid(token,selectedRun,selectedCase))notify(error.message,true);}
    finally{if(valid(token,selectedRun,selectedCase)){posting=false;updateButtons();}}
  }
  function downloadTemplate(){if(!exchange?.import_template)return;const blob=new Blob([JSON.stringify(exchange.import_template,null,2)+'\n'],{type:'application/json'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='second-solver-'+caseId+'-template.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),0);}
  const click=event=>{
    const button=event.target.closest('button[data-verification]');if(!button||!host.contains(button))return;event.stopPropagation();event.preventDefault();if(button.disabled)return;
    const action=button.dataset.verification;
    if(action==='refresh')refresh();
    else if(action==='template')downloadTemplate();
    else if(action==='export')mutate('solver-exchange',{action:'export'});
    else if(action==='benchmark')mutate('solver-exchange',{action:'benchmark'});
    else if(action==='cancel')mutate('numerical-verification',{action:'cancel'});
    else if(action==='import'){try{const raw=$('json').value;if(raw.length>1024*1024)throw new Error('Result JSON must be smaller than 1 MB.');mutate('solver-exchange',{action:'import',payload:JSON.parse(raw)});}catch(error){notify(error.message,true);}}
    else if(action==='start'){
      try{const sizes=$('sizes').value.split(',').map(v=>Number(v.trim())),tolerance=Number($('tolerance').value)/100,nodes=Number($('node-limit').value);
        if(sizes.length!==3||sizes.some(v=>!Number.isFinite(v)||v<=0)||!(sizes[0]>sizes[1]&&sizes[1]>sizes[2]))throw new Error('Enter three positive mesh sizes in decreasing order.');
        if(!Number.isFinite(tolerance)||tolerance<.001||tolerance>.5)throw new Error('Allowed change must be between 0.1% and 50%.');
        if(!Number.isInteger(nodes)||nodes<100||nodes>6000)throw new Error('Maximum nodes must be between 100 and 6,000.');
        if(!$('confirm').checked)throw new Error('Confirm the bounded screening study first.');
        remember();mutate('numerical-verification',{action:'convergence',mesh_sizes_mm:sizes,relative_tolerance:tolerance,max_nodes:nodes,max_elements:12000,max_dof:Math.min(18000,nodes*3),memory_budget_mb:512,timeout_s:120});
      }catch(error){notify(error.message,true);}
    }
  };
  const change=async event=>{const name=event.target.dataset.verification;if(!name)return;event.stopPropagation();if(name==='case'&&!caseControlled)await choose(event.target.value);else if(name==='metric'){renderNumerical();remember();}else if(name==='confirm')updateButtons();else if(name==='file'){
    const file=event.target.files?.[0];if(!file)return;const token=epoch,selectedRun=run,selectedCase=caseId;
    try{if(file.size>1024*1024)throw new Error('Result JSON must be smaller than 1 MB.');const value=await file.text();if(!valid(token,selectedRun,selectedCase))return;JSON.parse(value);$('json').value=value;remember();notify('File loaded locally. Select Validate and compare results to import it.');}catch(error){if(valid(token,selectedRun,selectedCase))notify(error.message,true);}
  }else remember();};
  const input=()=>remember();
  host.addEventListener('click',click);host.addEventListener('change',change);host.addEventListener('input',input);updateButtons();
  function destroy(){disposed=true;epoch++;controller?.abort();clearTimeout(timer);host.removeEventListener('click',click);host.removeEventListener('change',change);host.removeEventListener('input',input);drafts.clear();}
  return {setContext,refresh,destroy};
}
