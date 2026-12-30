const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);
const TONE = {PASS: "good", FAIL: "bad", SCREENED_PASS: "info", DRAFTED: "info", OPEN: "warn", NOT_EVALUATED: "warn",
  INCOMPLETE: "warn", NO_EVIDENCE: "warn", NOT_AVAILABLE: "warn", RANGE_ONLY: "warn", CALCULATED: "good",
  PROPOSED: "info", PROPOSED_WITH_NEW_FAILURES: "warn", NO_FIX_FOUND: "bad", RUNNING: "info", DONE: "good",
  FAILED: "bad", PENDING: "warn", CONFIRMED: "good", NOT_CONFIRMED: "bad", STALE: "warn", CURRENT: "good", NOT_RUN:"info", INTERRUPTED:"bad"};
const WORDS = {SCREENED_PASS: "Screened pass", NOT_EVALUATED: "Not evaluated", NO_EVIDENCE: "No evidence",
  RANGE_ONLY: "Range only", PROPOSED_WITH_NEW_FAILURES: "Proposed, fails another rule", NO_FIX_FOUND: "No fix found",
  NOT_CONFIRMED: "Not confirmed"};
const pill = status => '<span class="pill ' + (TONE[status] || "info") + '">' + esc(WORDS[status] || status.charAt(0) + status.slice(1).toLowerCase().replaceAll("_", " ")) + "</span>";
const num = (value, digits = 3) => value === null || value === undefined ? "–" : Number.isFinite(Number(value)) ? String(Number(Number(value).toPrecision(digits))) : "–";
const table = (label, head, rows) => rows.length ? '<div class="table-wrap" tabindex="0" role="region" aria-label="' + esc(label) +
  '"><table><thead><tr>' + head.map(h => '<th scope="col">' + h + "</th>").join("") + "</tr></thead><tbody>" + rows.join("") + "</tbody></table></div>" : "";
// Shared by the stage drawer and the compatibility review page. Every instance
// owns its run, requests, polling and controls; importing this file has no effects.
export function createVerificationPanel({onStatus = () => {}, onError = () => {}} = {}) {
let data = null, run = "", stage = null, container = null, showAll = false, poll = null;
let generation = 0, controller = null, inFlight = null, disposed = false, submitting = false;
let renderedKey = "", renderedRevision = "", renderedHtml = "";
const $ = id => container?.querySelector('[id="' + id + '"]');

// Text from the AI layer: who wrote it, and why the rules' text is shown when the model's was not used.
function aiText(item, label) {
  if (!item) return "";
  const origin = item.source === "model" ? '<span class="pill info">AI draft · ' + esc(item.model) + " · checked</span>"
    : '<span class="pill warn">Rule-based text</span>';
  return '<div class="callout"><p><strong>' + esc(label) + "</strong> " + origin + (data.ai_current ? '' : ' '+pill('STALE')) + "</p><p>" + esc(item.text) + "</p>" +
    (item.reason ? '<p class="draft-note">' + esc(item.reason) + "</p>" : "") + "</div>";
}
const summaryOf = module => aiText(data.ai_summary?.modules?.[module], "Summary");

async function api(route, body, signal) {
  const options = body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {signal};
  const response = await fetch(route, options), result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed.");
  return result;
}
function message(text) { onError(text); }
const file = path => "/api/runs/" + encodeURIComponent(run) + "/files/" + path.split("/").map(encodeURIComponent).join("/");
const link = (path, label) => '<a class="button" href="' + file(path) + '">' + esc(label) + "</a>";

function job(module, label) {
  const info = data.modules[module]?.job, busy = data.busy || submitting;
  const state = info ? pill(info.status) + (info.summary ? " " + esc(info.summary) : "") +
    (info.error ? '<br><span class="draft-error">' + esc(info.error) + "</span>" : "") +
    (info.finished_at ? ' <span class="draft-note">' + esc(info.finished_at.slice(0, 19).replace("T", " ")) + " UTC</span>" : "") : "";
  const study = data.modules[module]?.study;
  const currency = data.modules[module]?.currency || 'NOT_RUN';
  return '<p>'+pill(currency)+(currency==='STALE'?' This saved report has unverified or changed inputs. Re-run it before relying on its results.':'')+'</p><div class="export-grid">' + (study ? '<button class="wb-solve" data-run="' + module + '"' + (busy ? " disabled" : "") + ">" +
    esc(label) + "</button>" : '<span class="draft-error">No study file for this project in studies/.</span>') +
    (study ? ' <span class="draft-note">Inputs: ' + esc(study) + "</span>" : "") + "</div>" + (state ? "<p>" + state + "</p>" : "");
}

function requirements() {
  const status = data.requirements, order = ["FAIL", "STALE", "NOT_EVALUATED", "OPEN", "INCOMPLETE", "SCREENED_PASS", "DRAFTED", "PASS", "NO_EVIDENCE"];
  const rows = status.rows.filter(row => showAll || row.status !== "NO_EVIDENCE")
    .sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status))
    .map(row => '<tr><th scope="row">' + esc(row.req_id) + "</th><td>" + pill(row.status) + "</td><td>" +
      (row.lines.length ? row.lines.map(l => "<p><strong>" + esc(l.module) + "</strong> " + esc(l.evidence) + "</p>").join("") : '<span class="draft-note">No module has evidence yet.</span>') + "</td></tr>");
  const counts = order.filter(s => status.counts[s]).map(s => pill(s) + " " + status.counts[s]).join(" &nbsp; ");
  return '<article class="card" id="requirements"><h2>Requirements · ' + esc(data.concept || "") + "</h2>" +
    "<p>Each requirement with the evidence from M9 to M13, worst first. A requirement without evidence is never counted as a pass.</p>" +
    summaryOf("M9") +
    "<p>" + counts + "</p>" + requirementVisual(status.counts) +
    '<div class="export-grid"><button data-toggle="all" aria-pressed="' + showAll + '">Show requirements without evidence</button>' +
    (data.requirements.rows.length ? link("requirement_status.md", "Download table") : "") + "</div>" +
    table("Requirements", ["Requirement", "Status", "Evidence"], rows) + "</article>";
}

function m10() {
  const r = data.modules.M10.report, confirmJob = data.confirm_job;
  let body = summaryOf("M10") + job("M10", "Run M10 study");
  if (r) {
    const opt = r.optimum;
    body += feasibilityVisual(r.search) + "<p>" + esc(r.doe.points) + " design points (" + esc(r.doe.method) + "). " +
      esc(r.search.candidates_meeting_worst_case) + " predicted candidates met every gate at the worse side of the thickness tolerance; " +
      esc(r.search.lighter_candidates_failing_forming_rules ?? 0) + " lighter ones failed a forming rule.</p>";
    if (opt) {
      body += "<h3>Robust optimum · " + esc(num(opt.mass_g, 5)) + " g</h3>" +
        table("Optimum parameters", Object.keys(opt.values).map(esc), ["<tr>" + Object.values(opt.values).map(v => '<td class="num">' + esc(v) + "</td>").join("") + "</tr>"]) +
        table("Optimum checks", ["Gate", "Value", "Limit", "Where", "Margin", "Status"], opt.checks.map(c => "<tr><th scope=\"row\">" + esc(c.gate) +
          '</th><td class="num">' + esc(num(c.value, 4)) + " " + esc(c.unit) + '</td><td class="num">' + esc(c.operator + " " + c.limit + " " + c.unit) +
          "</td><td>" + esc(c.basis) + '</td><td class="num">' + esc((100 * c.margin).toFixed(1)) + " %</td><td>" + pill(c.status) + "</td></tr>")) +
        '<p class="draft-note">' + esc(opt.yield.basis) + "</p>";
    } else body += '<p class="draft-error">No candidate passed the robust check.</p>';
    const err = r.surrogate.error_estimate;
    body += "<h3>Surrogate error (" + esc(Object.values(err)[0]?.method || "") + ")</h3>" +
      table("Surrogate error", ["Gate", "RMSE", "% of range", "Largest error", "R²", "Inside 95% band"], Object.entries(err).map(([g, e]) =>
        '<tr><th scope="row">' + esc(g) + '</th><td class="num">' + esc(num(e.rmse) + " " + e.unit) + '</td><td class="num">' + esc(e.rmse_percent_of_range.toFixed(1)) +
        '</td><td class="num">' + esc(num(e.max_abs_error) + " " + e.unit) + '</td><td class="num">' + esc(e.r2.toFixed(3)) + '</td><td class="num">' + esc(Math.round(100 * e.share_inside_95_interval)) + " %</td></tr>")) +
      '<h3>Trade-off set</h3><img src="' + file("m10_optimisation/" + r.tradeoff.chart) + '" alt="Mass against the smallest gate margin for every design point, with the trade-off set and the robust optimum" style="width:100%;max-width:760px;height:auto">' +
      "<h3>Confirmation with CalculiX</h3><p>" + pill(r.confirmation.status) + " " +
      esc(r.confirmation.status === "PENDING" ? "Not run yet. The full cases on the optimum need your approval below." : (r.confirmation.note || "")) +
      (r.confirmation.run ? " Run " + esc(r.confirmation.run) + "." : "") + "</p>";
    if (r.confirmation.m9_cases) body += table("Confirmation cases", ["Case", "Requirements", "Solver", "Acceptance"], r.confirmation.m9_cases.map(c =>
      '<tr><th scope="row">' + esc(c.dvp_id) + "</th><td>" + esc(c.req_ids.join(", ")) + "</td><td>" + pill(c.solver_status) + "</td><td>" + pill(c.acceptance === "NOT_CONFIGURED" ? "NOT_EVALUATED" : c.acceptance) +
      (c.screening_only ? ' <span class="draft-note">screening</span>' : "") + "</td></tr>"));
    if (r.confirmation.by_thickness) body += table("Confirmation by sheet thickness", ["Sheet", "Thickness", "Run", "Status"], Object.entries(r.confirmation.by_thickness).map(([label, c]) =>
      '<tr><th scope="row">' + esc(label) + '</th><td class="num">' + esc(c.thickness_mm) + " mm</td><td>" + esc(c.run) + "</td><td>" + pill(c.status) + "</td></tr>"));
    if (opt) body += '<div class="draft-decide"><label>Sheet <select id="confirm-thickness"><option value="nominal">Nominal</option><option value="thinnest">Thinnest (nominal minus tolerance)</option></select></label>' +
      '<label><input type="checkbox" id="confirm-low-memory"> Low-memory solver for static cases (iterative, slower)</label>' +
      '<label><input type="checkbox" id="approve-solves"> CalculiX may run every case on the optimum (one at a time, about 15 minutes, 6 to 7 GB of memory, less with the low-memory solver)</label>' +
      '<button data-run="M10_CONFIRM"' + (data.busy || submitting || !data.modules.M10.current ? " disabled" : "") + ">Confirm with CalculiX</button></div>" +
      (confirmJob ? "<p>" + pill(confirmJob.status) + " " + esc(confirmJob.summary || confirmJob.error || "") + (confirmJob.run ? " · run " + esc(confirmJob.run) : "") + "</p>" : "");
  }
  return '<article class="card" id="m10"><h2>M10 · Design optimisation</h2><p>Design of experiments over the study variables, a surrogate with an error estimate, the lightest design that passes every gate at the thinnest and thickest sheet, and the trade-off set. The engineer picks from the trade-off set.</p>' + body + "</article>";
}

function m11() {
  const r = data.modules.M11.report;
  let body = summaryOf("M11") + job("M11", "Run M11 check");
  if (r) {
    const flat = r.flat_pattern;
    body += "<p>" + ["PASS", "FAIL", "NOT_EVALUATED"].map(s => pill(s) + " " + r.summary[s]).join(" &nbsp; ") + " rule checks on " + esc(r.concept_id) + ", " + esc(r.thickness_mm) + " mm.</p>" +
      "<h3>Flat pattern</h3><p>" + pill(flat.status) + " " + esc(flat.reason || "") + "</p>" +
      (flat.blank_mm && Object.keys(flat.blank_mm).length ? table("Blank sizes", ["K-factor", "Blank (mm)"], Object.entries(flat.blank_mm).map(([k, b]) => '<tr><td class="num">' + esc(k) + '</td><td class="num">' + esc(b.join(" × ")) + "</td></tr>")) : "") +
      blankVisual(flat.blank_mm) +
      springbackVisual(r.springback) +
      (flat.dxf?.length ? '<div class="export-grid">' + flat.dxf.map(name => link("m11_dfm/" + name, "DXF " + name.split("_flat_")[1])).join("") + "</div>" : "") +
      (r.springback.length ? "<h3>Springback allowance</h3>" + table("Springback", ["Bend", "Target", "Tool angle", "Overbend", "Basis"], r.springback.map(s =>
        '<tr><th scope="row">' + esc(s.bend) + '</th><td class="num">' + esc(s.target_deg) + '°</td><td class="num">' + esc(s.tool_deg) + '°</td><td class="num">' + esc(s.overbend_deg) + "°</td><td>" + esc(s.basis + ", " + s.yield_MPa + " MPa") + "</td></tr>")) : "") +
      "<h3>Blank against stocked sheet</h3><p>" + pill(r.blank_vs_stock.status) + " " + esc(r.blank_vs_stock.reason || "") + "</p>" +
      "<h3>Smallest margins</h3>" + table("Smallest margins", ["Rule", "Feature", "Value", "Limit", "Margin", "Status"], r.tightest.map(rowHtml)) +
      '<details><summary>All rule checks (' + r.rules.length + ")</summary>" + table("All rule checks", ["Rule", "Feature", "Value", "Limit", "Margin", "Status"], r.rules.map(rowHtml)) + "</details>" +
      "<h3>Proposed fixes</h3>" + (r.fixes.length ? table("Proposed fixes", ["Use", "Rule at feature", "Change", "Reason", "Status"], r.fixes.map((f, i) =>
        "<tr><td>" + (f.parameter ? '<input type="checkbox" data-fix="' + i + '" aria-label="Approve this fix">' : "") + "</td><th scope=\"row\">" + esc(f.rule + " at " + f.feature) +
        "</th><td>" + (f.parameter ? esc(f.parameter + ": " + f.from + " → " + f.to) : "–") + "</td><td>" + esc(f.reason) +
        (f.new_failures?.length ? '<br><span class="draft-error">Fails: ' + esc(f.new_failures.join(", ")) + "</span>" : "") +
        (f.explanation?.source === "model" ? '<br><span class="draft-note">AI explanation (' + esc(f.explanation.model) + ", checked): " + esc(f.explanation.text) + "</span>" : "") +
        "</td><td>" + pill(f.status) + "</td></tr>")) +
        '<div class="draft-decide"><label>Approving engineer<input id="approver" maxlength="100"></label><button data-run="M11_APPLY"' + (data.busy || submitting || !data.modules.M11.current ? " disabled" : "") + ">Apply approved fixes</button></div>"
        : "<p>No rule failed, so there is nothing to fix.</p>") +
      (data.apply_job ? "<p>" + pill(data.apply_job.status) + " " + esc(data.apply_job.summary || data.apply_job.error || "") + "</p>" : "");
  }
  return '<article class="card" id="m11"><h2>M11 · Sheet-metal manufacturability</h2><p>Every forming rule on every feature, the flat pattern as DXF, springback allowance and proposed fixes. The engineer approves each fix before it changes the CAD.</p>' + body + "</article>";
}
const rowHtml = r => '<tr><th scope="row">' + esc(r.label) + "</th><td>" + esc(r.feature) + '</td><td class="num">' + esc(num(r.value_mm, 4)) + '</td><td class="num">' +
  esc((r.bound === "at_most" ? "≤ " : "≥ ") + num(r.limit_mm, 4)) + '</td><td class="num">' + esc(num(r.margin_mm, 3)) + "</td><td>" + pill(r.status) + "</td></tr>";

function m12() {
  const r = data.modules.M12.report;
  let body = summaryOf("M12") + job("M12", "Run M12 check");
  if (r) {
    const p = r.mistake_proofing;
    body += toolClearanceVisual(r.tool_access) + "<h3>Tool access</h3>" + table("Tool access", ["Hole", "Tool envelope", "Interference", "Largest clear tool", "Status"], r.tool_access.map(a =>
      '<tr><th scope="row">' + esc(a.hole) + '</th><td class="num">Ø' + esc(a.tool_diameter_mm) + " × " + esc(a.tool_length_mm) + ' mm</td><td class="num">' + esc(a.interference_mm3) +
      ' mm³</td><td class="num">Ø' + esc(a.largest_clear_diameter_mm) + " mm</td><td>" + pill(a.status) + "</td></tr>")) +
      "<h3>Mistake-proofing</h3><p>" + pill(p.status) + "</p>" + (p.findings?.length ? "<ul>" + p.findings.map(f => "<li>" + esc(f) + "</li>").join("") + "</ul>" : "<p>The foot does not fit its pins turned round or as its mirror image.</p>") +
      (p.fix ? '<p class="draft-note">' + esc(p.fix) + "</p>" : "") + aiText(p.explanation, "Explanation") +
      aiText(r.operator_note?.text ? r.operator_note : null, "Operator note") +
      "<h3>Weld nuts</h3>" + table("Weld nuts", ["Hole", "Across flats", "Status"], r.weld_nuts.map(n => '<tr><th scope="row">' + esc(n.hole) + '</th><td class="num">' + esc(n.across_flats_mm ?? "–") + " mm</td><td>" + pill(n.status) + "</td></tr>")) +
      "<h3>Assembly sequence</h3>" + table("Assembly sequence", ["Step", "Who", "Hole", "Into"], r.sequence.map(s => '<tr><td class="num">' + esc(s.step) + "</td><td>" + esc(s.by) + "</td><td>" + esc(s.hole) + "</td><td>" + esc(s.into) + "</td></tr>")) +
      '<div class="export-grid">' + link("m12_dfa/" + r.instruction_sheet, "Instruction sheet") + "</div>" +
      "<h3>Not checked</h3><ul>" + r.not_checked.map(t => "<li>" + esc(t) + "</li>").join("") + "</ul>";
  }
  return '<article class="card" id="m12"><h2>M12 · Assembly and joining</h2><p>Tool access in 3D at each fastener, weld-nut rules, whether the foot can be fitted turned or mirrored, and the assembly instruction sheet.</p>' + body + "</article>";
}

function m13() {
  const r = data.modules.M13.report;
  let body = summaryOf("M13") + job("M13", "Run M13");
  if (r) {
    if(r.post_forming_holes?.length)body += '<h3>Proposed final hole operation</h3><p>Conditional prediction using assumed fixture and drilling capability. Physical capability remains unvalidated. Target '+esc((100*r.post_forming_holes[0].required_probability).toFixed(4))+'%. The original formed-hole results remain below.</p>'+
      table('Post-forming hole proposal',['Hole','Position tolerance','Predicted within tolerance','95% confidence interval','Status'],r.post_forming_holes.map(p=>
        '<tr><th>'+esc(p.tag)+'</th><td>Ø'+esc(p.position_diameter_mm)+' mm</td><td>'+esc((100*p.pass_probability).toFixed(4))+'%</td><td>'+esc(p.confidence_95.map(v=>(100*v).toFixed(4)).join('–'))+'%</td><td>'+pill('PROPOSED')+'</td></tr>'))+
      '<p>Route: form, locate final A/B/C datums, drill from solid, deburr and inspect, weld nut, coat. Added fixture and machining costs require review.</p>';
    body += toleranceVisual(r.hole_positions, r.coplanarity) + "<h3>Hole positions</h3>" + table("Hole positions", ["Hole", "Bends from datum B", "Within tolerance", "99th percentile error", "Bend tolerance needed", "Status"], r.hole_positions.map(p =>
      '<tr><th scope="row">' + esc(p.feature) + "</th><td>" + esc(p.bends_between.join(", ") || "none") + '</td><td class="num">' + esc((100 * p.share_within_tolerance).toFixed(2)) + " % of Ø" + esc(p.position_tolerance_dia_mm) +
      '</td><td class="num">' + esc(p.radial_error_p99_mm) + ' mm</td><td class="num">' + (p.bend_tolerance_needed_deg ? "±" + esc(p.bend_tolerance_needed_deg) + "°" : "–") + "</td><td>" + pill(p.status) + "</td></tr>")) +
      (r.coplanarity ? "<h3>Coplanarity over " + esc(r.coplanarity.feet) + " feet</h3><p>" + pill(r.coplanarity.status) + " " + esc((100 * r.coplanarity.share_within).toFixed(2)) + " % within " + esc(r.coplanarity.limit_mm) + " mm (" + esc(r.coplanarity.basis) + ")</p>" : "") +
      "<h3>Bolt fit</h3><p>" + pill(r.floor_fastener.status) + " " + esc(r.floor_fastener.share_assembling !== undefined ? (100 * r.floor_fastener.share_assembling).toFixed(3) + " % assemble. " : "") + esc(r.floor_fastener.note || r.floor_fastener.reason || "") + "</p>" +
      "<h3>Geometric tolerances</h3>" + table("Geometric tolerances", ["Feature", "Control", "Tolerance", "Datums", "Source"], r.gdt.map(g =>
        '<tr><th scope="row">' + esc(g.feature) + "</th><td>" + esc(g.control) + "</td><td>" + esc(g.tolerance) + "</td><td>" + esc(g.datums) + "</td><td>" + esc(g.source) + "</td></tr>")) +
      "<h3>Draft drawing</h3>" + (r.files.drawing_pdf ? '<img src="' + file("m13_tolerancing/" + r.files.drawing_pdf.replace(".pdf", "_preview.png")) + '" alt="Draft drawing with four views, tolerance table, notes and title block" style="max-width:100%;height:auto;border:1px solid var(--rule)">' : "") +
      '<div class="export-grid">' + Object.values(r.files).map(name => link("m13_tolerancing/" + name, name.split(".").pop().toUpperCase())).join("") + "</div>";
  }
  return '<article class="card" id="m13"><h2>M13 · Tolerancing and drawing release</h2><p>Datums and GD&amp;T from the requirements, a Monte Carlo stack of hole positions that carries bend-angle scatter, and the draft drawing. The engineer releases it.</p>' + body + "</article>";
}

function ai() {
  if(data.ai_paused) return '<article class="card" id="ai"><h2>AI assistance paused</h2><p>Engineering calculations and rule-based reports remain available. Local model calls are disabled.</p></article>';
  const s = data.ai_summary, j = data.ai_job, made = s ? Object.values(s.modules) : [];
  return '<article class="card" id="ai"><h2>AI first pass</h2><p>The local model (' + esc(data.ai_model) + ") words summaries, fix explanations and operator notes " +
    "from each module's own report. Every number, code and pass or fail it writes is checked against that report; a draft that adds or turns round anything is not used, " +
    "and the rules' text is shown instead. No result, limit or approval comes from the model.</p>" +
    '<div class="export-grid"><button class="wb-solve" data-run="AI_SUMMARY"' + (data.busy || submitting ? " disabled" : "") + ">Draft AI summaries</button>" +
    (s ? link("ai_summary.md", "Download summary") : "") + "</div>" +
    (j ? "<p>" + pill(j.status) + " " + esc(j.summary || j.error || "") + "</p>" : "") +
    (made.length ? "<p>" + made.filter(m => m.source === "model").length + " of " + made.length + " summaries written by the model.</p>" : "") + "</article>";
}
function render() {
  if (!container || !stage || disposed) return;
  const key = run + "/" + stage;
  if (!data) {
    container.innerHTML = '<article class="card"><p role="status">Loading ' + esc(stage === "all" ? "M9–M13" : stage) + ' for ' + esc(run) + '…</p></article>';
    renderedKey = renderedHtml = "";
    return;
  }
  const renderStage = {M9: () => requirements() + ai(), M10: m10, M11: m11, M12: m12, M13: m13};
  const context = '<p class="verification-context">Run <strong>' + esc(data.run) + '</strong> · Project ' + esc(data.project) + ' · Concept ' + esc(data.concept || "–") + '</p>';
  const html = context + (stage === "all" ? ai() + requirements() + m10() + m11() + m12() + m13() : renderStage[stage]?.() || "");
  // Keep review inputs across job/status polls, but invalidate them when the
  // underlying report or its currency changes. A stale approval is never reused.
  const reviewBasis = item => ({report: item?.report, currency: item?.currency});
  const revision = JSON.stringify(stage === "M10" ? reviewBasis(data.modules.M10) : stage === "M11" ? reviewBasis(data.modules.M11) : Object.fromEntries(Object.entries(data.modules).map(([id, item]) => [id, reviewBasis(item)])));
  if (renderedKey === key && renderedHtml === html && renderedRevision === revision) return;
  const preserve = renderedKey === key && renderedRevision === revision;
  const controls = preserve ? [...container.querySelectorAll("input,select,textarea")].map((element, index) => ({
    index, value: element.value, checked: element.checked,
    focused: element === document.activeElement, start: element.selectionStart, end: element.selectionEnd,
  })) : [];
  const expanded = preserve ? [...container.querySelectorAll("details")].map(element => element.open) : [];
  container.innerHTML = html;
  const elements = [...container.querySelectorAll("input,select,textarea")];
  controls.forEach(saved => {
    const element = elements[saved.index];
    if (!element) return;
    element.value = saved.value;
    element.checked = saved.checked;
    if (saved.focused) {
      element.focus({preventScroll: true});
      if (saved.start !== null && element.setSelectionRange) element.setSelectionRange(saved.start, saved.end);
    }
  });
  [...container.querySelectorAll("details")].forEach((element, index) => { if (expanded[index]) element.open = true; });
  renderedKey = key; renderedRevision = revision; renderedHtml = html;
}

function schedule() {
  clearTimeout(poll);
  if (!disposed && run && container && stage) {
    const running = data?.busy || Object.values(data?.modules || {}).some(m => m.job?.status === "RUNNING");
    poll = setTimeout(() => refresh().catch(() => {}), running ? 4000 : 8000);
  }
}

async function refresh() {
  if (!run || disposed) return;
  if (inFlight) return inFlight;
  const requestedRun = run, requestedGeneration = generation;
  controller = new AbortController();
  const signal = controller.signal;
  const pending = (async () => {
    try {
      const result = await api("/api/reported/" + encodeURIComponent(requestedRun), undefined, signal);
      if (disposed || requestedGeneration !== generation || requestedRun !== run) return;
      const changed = JSON.stringify(result) !== JSON.stringify(data);
      data = result;
      render();
      if (changed) onStatus();
    } catch (error) {
      if (error.name !== "AbortError" && !disposed && requestedGeneration === generation) message(error.message);
      // Errors are reported through onError; polling can recover on the next tick.
    } finally {
      if (inFlight === pending) inFlight = null;
      if (requestedGeneration === generation) schedule();
    }
  })();
  inFlight = pending;
  return pending;
}

async function click(event) {
  const toggle = event.target.closest("[data-toggle]");
  const button = event.target.closest("[data-run]");
  if ((!toggle && !button) || !container?.contains(toggle || button)) return;
  // The workbench also uses data-run to select saved runs. Module actions must
  // remain inside this controller rather than selecting a run called "M11".
  event.stopPropagation();
  event.preventDefault();
  if (toggle) { showAll = !showAll; render(); return; }
  if (!data || submitting || button.disabled) return;
  const requestedRun = run, requestedGeneration = generation;
  const module = button.dataset.run, body = {module};
  if (module === "M10_CONFIRM") Object.assign(body, {approve_solves: Boolean($("approve-solves")?.checked),
    thickness: $("confirm-thickness")?.value || "nominal", low_memory: Boolean($("confirm-low-memory")?.checked)});
  if (module === "M11_APPLY") {
    body.approver = $("approver")?.value || "";
    body.approved = [...container.querySelectorAll("[data-fix]:checked")].map(box => {
      const fix = data.modules.M11.report.fixes[Number(box.dataset.fix)];
      return {parameter: fix.parameter, to: fix.to, rule: fix.rule, feature: fix.feature};
    });
  }
  submitting = true;
  render();
  try {
    await api("/api/reported/" + encodeURIComponent(requestedRun) + "/run", body);
    if (requestedGeneration === generation && requestedRun === run && !disposed) {
      // A read already in flight may predate the mutation. Let it settle first.
      if (inFlight) await inFlight;
      await refresh();
    }
  } catch (error) {
    if (requestedGeneration === generation && !disposed) message(error.message);
  } finally {
    if (requestedGeneration === generation && !disposed) { submitting = false; render(); }
  }
}

function setContext(context) {
  if (disposed) return;
  const nextRun = context.run || "", nextStage = context.stage || null, nextContainer = context.container || null;
  const runChanged = nextRun !== run;
  const mountChanged = nextContainer !== container || nextStage !== stage;
  if (runChanged) {
    generation++; controller?.abort(); inFlight = null;
    run = nextRun; data = null; submitting = false; showAll = false;
    renderedKey = renderedRevision = renderedHtml = "";
  }
  if (container !== nextContainer) {
    container?.removeEventListener("click", click);
    container = nextContainer;
    container?.addEventListener("click", click);
    renderedKey = renderedRevision = renderedHtml = "";
  }
  stage = nextStage;
  if (runChanged || mountChanged) { render(); schedule(); }
  if (runChanged && run) refresh();
}

function status(id) {
  if (!data) return [run ? "Loading…" : "No run selected", ""];
  if (id === "M9") {
    const counts = data.requirements?.counts || {};
    if (counts.STALE) return [counts.STALE + " stale requirements", "warn"];
    if (counts.FAIL) return [counts.FAIL + " requirements fail", "bad"];
    const evidence = (data.requirements?.rows || []).filter(row => row.status !== "NO_EVIDENCE").length;
    return [evidence ? evidence + " requirements with evidence" : "No evidence", ""];
  }
  const item = data.modules[id];
  if (!item) return ["No output", ""];
  if (item.job?.status === "RUNNING") return ["Running", "warn"];
  if (["FAILED", "INTERRUPTED"].includes(item.job?.status)) return [item.job.status === "FAILED" ? "Run failed" : "Interrupted", "bad"];
  if (item.currency === "STALE") return ["Saved report is stale", "warn"];
  if (item.report) return ["Report available", ""];
  return [item.study ? "Not run" : "No study configured", ""];
}

function destroy() {
  disposed = true; generation++; controller?.abort(); clearTimeout(poll);
  container?.removeEventListener("click", click);
  container = null;
}

return {setContext, refresh, status, destroy};
}
import {requirementVisual, feasibilityVisual, blankVisual, springbackVisual, toolClearanceVisual, toleranceVisual} from "./stage-visuals.js";
