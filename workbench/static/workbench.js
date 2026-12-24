import { createViewer } from "./viewer.js";
import { createVerificationPanel } from "./verify.js";
import "./downstream.js";
import {createSimulationPanel} from "./simulation-panel.js";
import {createVerificationTools} from "./verification-tools.js";
import {createFullRefinementPanel} from "./full-refinement-panel.js";

// Title, short name for the stage bar, and one line for a reader who has not seen the pipeline before.
const STAGES = {
  M4: ["Concepts", "Concepts", "Bracket shapes built from the part's dimensions. Each one is checked against the sheet-metal forming rules."],
  M5: ["Concept screening", "Screening", "Each concept must clear every gate. The ones that do are ranked by a weighted score from quick estimates."],
  M6: ["Design risks (DFMEA)", "Risks", "How the bracket could fail, what that would cause, and how it would be caught. An engineer sets every rating."],
  M7: ["Verification plan and evidence", "Verification", "Which test or simulation covers each requirement, and what is on record so far."],
  M8: ["Simulation set-up and results", "Simulation", "The mesh, the CalculiX files and the solver results for the chosen concept."],
  M9: ["Visual results and requirement evidence", "Visual results", "Inspect mesh, load cases, saved stress and displacement fields, and their requirement evidence."],
  M10: ["Design optimisation", "Optimisation", "Design experiments, surrogate accuracy, robust candidates and confirmation with CalculiX."],
  M11: ["Sheet-metal manufacturability", "Manufacturing", "Forming rules, flat patterns, springback and engineer-approved geometry corrections."],
  M12: ["Assembly and joining", "Assembly", "Tool access, mistake-proofing, weld nuts and assembly instructions for the selected design."],
  M13: ["Tolerancing and drawings", "Tolerancing", "Tolerance stacks, fit, geometric tolerances and draft drawing downloads for engineering review."],
  audit: ["Run log and files", "Files", "What each stage did, and every file this run saved."],
};
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? "-").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);
const enc = encodeURIComponent;
const fmt = (value, digits = 2) => value == null ? "-" : Number(value).toLocaleString(undefined, {
  maximumFractionDigits: digits,
});
const day = value => value ? new Date(value).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" }) : "";
const sentence = text => String(text).replaceAll("_", " ").toLowerCase().replace(/^./, char => char.toUpperCase());
const plural = (count, one, many = one + "s") => count + " " + (count === 1 ? one : many);
const badge = (text, kind = "") => '<span class="pill ' + kind + '">' + escapeHtml(text) + "</span>";
const row = values => "<tr>" + values.map(value => "<td>" + value + "</td>").join("") + "</tr>";
const table = (headings, rows) => '<div class="table-wrap" tabindex="0" role="region" aria-label="' +
  escapeHtml(headings[0] + " table") + '"><table><thead><tr>' +
  headings.map(h => { const [name, limit] = h.split("\n"); return '<th scope="col">' + escapeHtml(name) + (limit ? "<small>" + escapeHtml(limit) + "</small>" : "") + "</th>"; }).join("") +
  "</tr></thead><tbody>" + rows.join("") + "</tbody></table></div>";
const list = values => "<ul>" + values.map(value => "<li>" + escapeHtml(value) + "</li>").join("") + "</ul>";
const card = (title, html) => '<article class="card"><h2>' + escapeHtml(title) + "</h2>" + html + "</article>";
const disclosure = (id, title, html, summary = "") => '<details class="card" data-section="' + id +
  '"><summary>' + escapeHtml(title) + summary + "</summary>" + html + "</details>";
const metric = (label, value) => '<div class="metric"><small>' + escapeHtml(label) +
  "</small><strong>" + escapeHtml(value) + "</strong></div>";
const callout = (kind, html) => '<div class="callout ' + kind + '">' + html + "</div>";
const shortId = cid => cid.split("_")[0];
const conceptId = item => item.artifact.parameters.concept_id;
const conceptLabel = item => view().templates[item.artifact.parameters.template_name].label + " · " + fmt(item.artifact.parameters.thickness_mm) + " mm";

// Labels, ranges and notes come from the project of the selected run.
const view = () => state.data.project_view;
const conceptName = cid => {
  const item = state.data.concepts.find(concept => conceptId(concept) === cid);
  return '<strong>' + escapeHtml(shortId(cid)) + "</strong>" + (item ? " " + escapeHtml(conceptLabel(item)) : "") +
    '<small class="code">' + escapeHtml(cid) + "</small>";
};
const labelOf = key => view().dimensions[key]?.label || key;
const state = {stage:"M4", display:"cad", runs:[], data:null, run:"", concept:"", camera:"iso", draft:{}, drawer:false};
let viewer, viewKey="", generation=0, busy=false, syncing=false, coreKey="", metricsKey="";
let noticeSource = "", noticeTimer, drawerKey = "", nextPoll = 0, drawerPending = false;
let rtmQuery = "", rtmStatus = "";
let preview, timer, version=0, pending=false, previewError="", blueprint="", feature="";
const hasDraft = () => Object.keys(state.draft).length > 0;
const locked = () => state.runs.some(run => ["running","awaiting_review"].includes(run.status));
const currentConcept = () => state.data?.concepts.find(item => conceptId(item) === state.concept);
const lastReview = stage => state.data?.reviews[stage]?.at(-1);
const stageAudit = stage => state.data?.audit.find(entry => entry.module_id === stage);
const base = () => "/api/runs/" + enc(state.run);
const fileUrl = file => base() + "/files/" + file.split("/").map(enc).join("/");
function link(file, label) {
  return '<a class="button" href="' + fileUrl(file) + '">' + escapeHtml(label || file.split("/").at(-1)) + "</a>";
}
function fileList(files) {
  return '<ul class="file-list">' + files.map(file => '<li><a href="' + fileUrl(file) + '">' + escapeHtml(file.split("/").at(-1)) + "</a></li>").join("") + "</ul>";
}
async function api(route, body) {
  const options = body ? { method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body) } : {};
  const response = await fetch(route, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}
// Problems stay until they are dismissed or solved. Confirmations go away on their own.
function message(text="", source="action", tone="bad") {
  clearTimeout(noticeTimer);
  noticeSource = text ? source : "";
  $("message").textContent = text;
  $("notice").className = "wb-notice " + tone;
  $("notice").hidden = !text;
  if (tone === "good") noticeTimer = setTimeout(message, 7000);
}
const done = text => message(text, "action", "good");
const isVerificationStage = stage => /^M(?:9|1[0-3])$/.test(stage);
const verification = createVerificationPanel({
  onStatus: () => renderNav(),
  onError: error => message(error.message || String(error)),
});
const engineeringReview = window.VAIPERReviewPanel.createReviewPanel({
  onError: error => message(error?.message || String(error || "")),
});
const verificationTools = createVerificationTools($("verification-tools"));
const fullRefinement = createFullRefinementPanel($("full-refinement-panel"));
let simulationCase = "", simulationRun = "";
const simulation = createSimulationPanel($("simulation-panel"), {onCaseChange: context => {
  if (context.run !== state.run) return;
  simulationCase = context.caseId;
  verificationTools.setContext({run: state.run, stage: state.drawer ? state.stage : null, caseId: simulationCase})
    .catch(error => message(error.message || String(error)));
}});
function syncStagePanels() {
  const active = state.drawer && isVerificationStage(state.stage);
  verification.setContext({run: state.run, stage: active ? state.stage : null,
    container: active ? $("stage-content") : null});
  $("downstream-review").hidden = !active;
  if (simulationRun !== state.run) { simulationRun = state.run; simulationCase = ""; }
  simulation.setContext({run: state.run, stage: state.drawer ? state.stage : null});
  fullRefinement.setContext({run: state.run, stage: state.drawer ? state.stage : null});
  verificationTools.setContext({run: state.run, stage: state.drawer ? state.stage : null, ...(simulationCase ? {caseId: simulationCase} : {})})
    .catch(error => message(error.message || String(error)));
  engineeringReview.setContext({run: state.run, stage: active ? state.stage : null,
    container: active ? $("review-settings-panel") : null})
    .catch(error => message(error.message || String(error)));
}
function pressed(key, value) {
  document.querySelectorAll("[data-"+key+"]").forEach(button =>
    button.setAttribute("aria-pressed", button.dataset[key] === value));
}
function controls() {
  const options = state.runs.map(run => {
    // A run started on this page has a generated ID. Any other run was named by a person, so show that name.
    const label = run.id === "full_m4_m8_demo" ? "Baseline demo" :
      (run.parent ? "Revision" : !run.id.startsWith("run-") ? run.id : run.gated ? "Gated run" : "Demo run") + " · " + day(run.created_at);
    return '<option value="' + escapeHtml(run.id) + '">' + escapeHtml(label) + "</option>";
  }).join("");
  if ($("run-select").innerHTML !== options) $("run-select").innerHTML = options;
  $("run-select").value = state.run;
  $("run-select").disabled = !state.runs.length;
  const active = locked();
  $("run-new").disabled = busy || active || pending || Boolean(previewError);
  $("run-new").textContent = active ? "Run in progress" : hasDraft() ? "Run changed shape…" : "Run M4–M8…";
  $("register").disabled = !currentConcept() || pending || Boolean(previewError);
  $("register").setAttribute("aria-pressed", Boolean(blueprint));
  renderDraftBar();
}
function renderCanvas() {
  const item = currentConcept();
  $("viewport-label").innerHTML = item ? conceptName(conceptId(item)) : "";
  $("step-link").innerHTML = item ? link("m4_concepts/" + conceptId(item) + ".step", "Download saved STEP") : "";
  $("cad-hint").hidden = state.display !== "cad" || !item;
  $("cad-canvas").hidden = state.display !== "cad";
  $("topology-view").hidden = state.display !== "topology";
  pressed("display", state.display);
  if (state.display === "topology") {
    const image = "m4_concepts/load_path.png";
    $("cad-message").textContent = "";
    $("topology-view").innerHTML = state.data?.files.includes(image) ?
      '<figure><img src="' + fileUrl(image) + '" alt="Map of where material carries the load, from topology optimisation"><figcaption>' + escapeHtml(view().load_path_caption) + '</figcaption></figure>' :
      "This run has no load path image. M4 makes it.";
  } else {
    loadGeometry(item);
  }
}
async function loadGeometry(item) {
  const key = item ? state.run + "/" + conceptId(item) : "";
  if (key && key === viewKey) { viewer?.resize(); return; }
  const request = ++generation;
  viewKey = key;
  $("cad-message").textContent = item ? "Loading the 3D model…" : state.data?.status === "running" ?
    "Building the bracket concepts…" : "Nothing to show yet. Choose Run M4–M8 to build the concepts.";
  if (!item) { viewer?.clear(); return; }
  try {
    viewer ??= createViewer($("cad-canvas"));
    const model = await api(base()+"/geometry/"+enc(conceptId(item)));
    if (request !== generation || preview) return;
    viewer.load(model, item.artifact.tagged_regions);
    viewer.setView(state.camera);
    pressed("view", state.camera);
    $("cad-message").textContent = "";
  } catch (error) {
    if (request === generation) {
      $("cad-message").textContent = "The 3D model could not be shown. You can still download the STEP file above.";
      console.error(error);
    }
  }
}
function clearDraft() {
  clearTimeout(timer);
  ++version; ++generation;
  state.draft = {};
  preview = null;
  previewError = coreKey = viewKey = feature = blueprint = "";
  pending = false;
  viewer?.clearBlueprint();
  $("feature-caption").textContent = "";
  $("feature-caption").hidden = true;
}
function setDraft(values) {
  const item = currentConcept();
  if (!item) return;
  for (const [key,value] of Object.entries(values)) {
    if (!Number.isFinite(value)) continue;
    if (item.artifact.parameters[key] === value) delete state.draft[key];
    else state.draft[key] = value;
    if ($("range-"+key)) $("range-"+key).value = value;
    if ($("input-"+key)) $("input-"+key).value = value;
  }
  const request = ++version;
  clearTimeout(timer);
  pending = true;
  previewError = "";
  controls();
  renderMetrics();
  timer = setTimeout(() => rebuildPreview(request), 170);
}
async function rebuildPreview(request) {
  if (!currentConcept()) return;
  try {
    const result = await api("/api/preview", {run:state.run, concept:state.concept, parameters:{...state.draft}});
    if (request !== version) return;
    preview = hasDraft() ? result : null;
    viewer ??= createViewer($("cad-canvas"));
    viewer.load(result.geometry, result.artifact.tagged_regions, true);
    viewer.showBlueprint(Boolean(blueprint));
    viewer.selectRegion(feature);
    $("cad-message").textContent = "";
    message();
  } catch (error) {
    if (request !== version) return;
    previewError = error.message;
    message(previewError);
  } finally {
    if (request === version) {
      pending = false;
      renderMetrics();
      controls();
    }
  }
}
function renderCore() {
  const items = state.data?.concepts || [], item = currentConcept();
  const signature = state.run + "/" + state.concept + "/" + items.length;
  if (coreKey === signature) return;
  coreKey = signature;
  if (!item) { $("core-panel").innerHTML = '<p class="muted">The dimensions appear here once a run has concepts.</p>'; return; }
  const parameters = item.artifact.parameters;
  function slider(key) {
    const {min,max,step,unit} = view().dimensions[key], value = state.draft[key] ?? parameters[key];
    return '<div class="wb-slider"><div class="wb-label"><label for="input-'+key+'">'+escapeHtml(labelOf(key))+
      '</label><span class="wb-value"><input type="number" id="input-'+key+'" data-dimension="'+key+'" min="'+min+'" max="'+max+'" step="any" value="'+value+
      '"><span class="wb-unit">'+escapeHtml(unit)+'</span></span></div><div class="wb-track"><input type="range" id="range-'+key+
      '" aria-label="'+escapeHtml(labelOf(key))+' slider" data-dimension="'+key+'" min="'+min+'" max="'+max+'" step="'+step+
      '" value="'+value+'"></div><div class="wb-scale"><span>'+min+'</span><span>'+max+'</span></div></div>';
  }
  const {core, extra} = view().templates[parameters.template_name];
  const choices = items.map(candidate => {
    const cid = conceptId(candidate);
    return '<option value="'+escapeHtml(cid)+'"'+(cid===state.concept?" selected":"")+">"+
      escapeHtml(shortId(cid)+" · "+conceptLabel(candidate))+"</option>";
  }).join("");
  $("core-panel").innerHTML = '<div class="wb-concept"><label for="concept-select">Concept</label>'+
    '<select id="concept-select">'+choices+'</select></div>' +
    core.map(slider).join("")+(extra.length ? '<details><summary>More dimensions ('+extra.length+')</summary>'+extra.map(slider).join("")+'</details>' : "");
}
const draftChanges = () => Object.entries(state.draft).map(([key, value]) =>
  labelOf(key) + " " + fmt(currentConcept().artifact.parameters[key]) + " → " + fmt(value) + " " + view().dimensions[key].unit);
function renderDraftBar() {
  const changed = currentConcept() && hasDraft();
  $("draft-bar").hidden = !changed;
  const html = changed ? "<strong>Preview only, not run</strong>" + list(draftChanges()) +
    '<button id="reset-draft">Undo changes</button>' : "";
  if ($("draft-bar").dataset.html !== html) $("draft-bar").innerHTML = $("draft-bar").dataset.html = html;
}
function hudRow(label, value, note = "", mark = "") {
  return '<div class="wb-hud-row"><span>'+escapeHtml(label)+(note ? "<small>"+escapeHtml(note)+"</small>" : "")+
    '</span><strong>'+escapeHtml(value)+mark+'</strong></div>';
}
function finding(text, kind) {
  return "<li>" + badge(kind === "bad" ? "Breaks a rule" : "To check", kind) + " " + escapeHtml(text) + "</li>";
}

// The latest current CalculiX result of each case. Limits and outcomes come from the saved record, never from here.
function solverResults(data) {
  const latest = {};
  for (const record of Object.values(data.evidence?.records || {})) {
    if (record.source !== "CALCULIX" || record.stale || !record.solver_result?.completed) continue;
    if (!latest[record.activity_id] || latest[record.activity_id].recorded_at < record.recorded_at) latest[record.activity_id] = record;
  }
  const cases = (data.dvp.cae_load_cases || []).filter(item => latest[item.dvp_id])
    .map(item => ({item, result: latest[item.dvp_id].solver_result}));
  const unlimited = cases.filter(({result}) => !result.acceptance_results?.length).map(({item}) => item);
  const checks = cases.flatMap(({item, result}) => (result.acceptance_results || []).map(check => ({...check, item})));
  return {cases, checks, noLimit: unlimited,
    exploratory: cases.some(({result}) => String(result.engineering_validity).startsWith("EXPLORATORY"))};
}
const checkName = check => check.metric.replace("_" + check.unit.replaceAll("/", "_"), "").replaceAll("_", " ")
  .replace("von mises", "von Mises").replace(/^./, char => char.toUpperCase());
const limitWords = check => ({">=": "at least ", "<=": "at most ", ">": "above ", "<": "below "}[check.operator] || check.operator + " ") + fmt(check.limit);
const checkLimit = check => limitWords(check) + " " + check.unit;
const CHECKS = {PASS: ["Meets limit", "good"], FAIL: ["Misses limit", "bad"]};
const checkBadge = check => badge(...(CHECKS[check.status] || ["Not evaluated", "warn"]));
const EXPLORATORY = "<strong>Exploratory.</strong> Solved on the nominal model with material and fixture assumptions. These numbers do not sign off a requirement.";
const SCREENING_STRESS = "<strong>Screening only.</strong> This case has no approved limit to compare with. Do not read its stress as a strength result.";
function solverPanel(data) {
  const heading = '<h3 class="wb-panel-title">CalculiX results</h3>';
  if (preview || pending || hasDraft()) return heading + '<p class="muted">Hidden while the dimensions are changed, because saved results belong to the saved shape.</p>';
  if (!data.mesh?.concept_id) return "";
  if (data.mesh.concept_id !== state.concept) return heading + '<p class="muted">This run set up the simulation for ' + escapeHtml(shortId(data.mesh.concept_id)) + ", not for this concept.</p>";
  const results = solverResults(data);
  if (!results.cases.length) return heading + '<p class="muted">Not solved in this run.</p>';
  return heading + (results.exploratory ? callout("warn", "<strong>Exploratory.</strong> These numbers do not sign off a requirement.") : "") + results.checks.map(check =>
    hudRow(checkName(check), check.status === "NOT_EVALUATED" ? "" : fmt(check.value) + " " + check.unit,
      "Limit: " + checkLimit(check), checkBadge(check))).join("") +
    (results.noLimit.length ? hudRow("Screening cases", "", results.noLimit.map(item => item.load_case_id).join(", "), badge("No limit set", "warn")) : "");
}
function solverCard(data) {
  const results = solverResults(data);
  if (!results.cases.length) return card("CalculiX results", '<p class="muted">No load case is solved in this run. The solver files are ready below.</p>');
  return card("CalculiX results", (results.exploratory ? callout("warn", EXPLORATORY) : "") +
    table(["Load case", "Result", "Value", "Limit", "Outcome"], results.checks.map(check => row([
      escapeHtml(check.item.name), escapeHtml(checkName(check)), check.status === "NOT_EVALUATED" ? "None" : escapeHtml(fmt(check.value) + " " + check.unit),
      escapeHtml(checkLimit(check).replace(/^./, char => char.toUpperCase())), checkBadge(check) + (check.reason ? "<p>" + escapeHtml(check.reason) + "</p>" : "")]))) +
    (results.noLimit.length ? "<h3>Also solved, for screening only</h3>" + callout("warn", SCREENING_STRESS) + list(results.noLimit.map(item => item.name.startsWith(item.load_case_id) ? item.name : item.load_case_id + " · " + item.name)) : ""));
}

function locatingFeaturesModeled(item) {
  const tags = new Set(item.artifact.tagged_regions?.map(region => region.tag));
  return view().locating.tags.every(tag => tags.has(tag));
}
const SAVED = "Saved in this run";
function renderMetrics() {
  const shown = preview || currentConcept();
  if (!shown) {
    metricsKey = "";
    $("concept-metrics").innerHTML = '<p class="muted">Results appear here once M4 has built the concepts.</p>';
    $("inspector").textContent = "";
    $("open-items").hidden = true;
    return;
  }
  const {artifact: art, dfm} = shown;
  const status = pending ? "Rebuilding…" : previewError ? "Not a valid shape" : preview ? "Changed, not saved" : SAVED;
  const solved = solverPanel(state.data), open = openItems(state.data);
  const key = JSON.stringify([state.run, state.concept, status, art, dfm, solved, open]);
  if (key === metricsKey) return;
  metricsKey = key;
  const toCheck = [...dfm.warnings, ...(dfm.unevaluated_checks || []).map(text => "Not evaluated: " + text)];
  $("concept-metrics").innerHTML = [
    status === SAVED ? "" : hudRow("Shape", status),
    hudRow(view().mass_label.split(" / ")[0], fmt(art.mass_g) + " g", "Limit: at most " + fmt(view().mass_limit_g) + " g"),
    hudRow("Size, X × Y × Z", art.bbox_mm.map(v => fmt(v)).join(" × ") + " mm"),
    hudRow("Forming rules", "", toCheck.length ? plural(toCheck.length, "point") + " still to check by hand" : "",
      dfm.passed ? badge("No rule broken", "good") : badge(plural(dfm.violations.length, "rule") + " broken", "bad")),
    view().locating ? hudRow(view().locating.label, "", "", locatingFeaturesModeled(shown) ? badge("Modelled, not inspected", "warn") : badge("Open: missing in CAD", "warn")) : "",
  ].join("") + solved;
  $("open-items").hidden = !open.length;
  $("open-items").innerHTML = open.length ? '<h2 id="open-title">Still open in this run</h2><ul class="open-list">' + open.map(([stage, text]) =>
    '<li><button data-stage="' + stage + '"><span>' + escapeHtml(text) + '</span><small>' + stage + "</small></button></li>").join("") + "</ul>" : "";
  const findings = [...dfm.violations.map(text => finding(text, "bad")), ...toCheck.map(text => finding(text, "warn"))];
  $("inspector").innerHTML = (findings.length ?
    '<details class="inspector-part"' + (dfm.passed ? "" : " open") + '><summary>Forming rule notes (' + findings.length + ')</summary><ul class="finding-list">' + findings.join("") + '</ul></details>' : "") +
    '<details class="inspector-part"><summary>Named holes and faces</summary><div class="export-grid">' +
    art.tagged_regions.map(region => '<button data-feature="' + escapeHtml(region.tag) +
      '" aria-pressed="' + (region.tag === feature) + '">' + escapeHtml(sentence(region.tag)) + '</button>').join("") +
    '</div></details>';
}

// Work that the saved records show as unfinished. Every count comes from the run, and nothing here judges a result.
function openItems(data) {
  const items = [], results = solverResults(data), cases = data.dvp.cae_load_cases || [];
  const waiting = results.checks.filter(check => check.status === "NOT_EVALUATED").length, missed = results.checks.filter(check => check.status === "FAIL").length;
  if (missed) items.push(["M8", plural(missed, "solver check misses its limit", "solver checks miss their limits")]);
  if (waiting) items.push(["M8", plural(waiting, "solver check has no answer", "solver checks have no answer")]);
  if (data.mesh.concept_id && cases.length > results.cases.length) items.push(["M8", plural(cases.length - results.cases.length, "load case") + " not solved"]);
  const inputs = data.working_load_assembly ? 0 : Object.values(data.working_load_readiness?.missing || {}).flat().length;
  if (inputs) items.push(["M8", plural(inputs, "engineering input") + " missing for the working-load check"]);
  if (data.dfmea.length > ratedRisks(data)) items.push(["M6", plural(data.dfmea.length - ratedRisks(data), "risk needs", "risks need") + " engineer ratings"]);
  const register = requirementCounts(data);
  if (register.total > register.PASSED) items.push(["M7", register.total - register.PASSED + " of " + plural(register.total, "requirement") + " not signed off"]);
  return items;
}
const ratedRisks = data => data.dfmea.filter(item => {
  const review = data.dfmea_reviews?.[item.item_id]?.at(-1);
  return review?.review_status === "ENGINEER_REVIEWED" && review.action_priority;
}).length;
function requirementCounts(data) {
  const ids = Object.keys(data.dvp.requirements || {}), counts = {total: ids.length, PASSED: 0};
  for (const id of ids) {
    const status = data.evidence?.requirements[id]?.status || "PLANNED";
    counts[status] = (counts[status] || 0) + 1;
  }
  return counts;
}

// What the numbers of a module can and cannot claim, from the engineering basis of the run.
const basisCheck = (data, module, title) => data.basis_checks?.[module] ? card(title,
  list(data.basis_checks[module].findings) + '<p><a href="/basis?run=' + encodeURIComponent(state.run) + '">Where each input comes from</a></p>') : "";

function renderM4(data) {
  if (!data.concepts.length) return "";
  const used = data.screening.selected_concept_id, locating = view().locating;
  return card(plural(data.concepts.length, "concept"), table(["Concept", "Mass (g)", "Forming rules", ...(locating ? [locating.label] : []), ""], data.concepts.map(item => {
    const cid = conceptId(item), {dfm, artifact} = item, provisional = "m4_concepts/" + cid + "_locator_draft.step";
    const cells = row([
      conceptName(cid) + (cid === used ? badge("Used in M6 to M8", "info") : ""),
      '<span class="num">' + fmt(artifact.mass_g) + "</span>",
      (dfm.passed ? badge("No rule broken", "good") : badge("Breaks a rule", "bad") + list(dfm.violations)),
      ...(locating ? [locatingFeaturesModeled(item) ? badge("Modelled, not inspected", "warn") : badge("Open: missing in CAD", "warn") +
        (view().templates[artifact.parameters.template_name].draft_locators && data.status === "complete" ?
          "<p>" + escapeHtml(locating.draft_note) + "</p>" + (data.files.includes(provisional) ? link(provisional, "Download provisional STEP") :
            '<button type="button" data-locator-draft="' + escapeHtml(cid) + '">Generate provisional STEP</button>') : "")] : []),
      '<button data-concept="' + escapeHtml(cid) + '" aria-label="Show ' + escapeHtml(cid) + ' in 3D">Show in 3D</button>',
    ]);
    return cid === used ? cells.replace("<tr>", '<tr class="recommended">') : cells;
  })));
}

function renderM5(data) {
  const scr = data.screening;
  if (data.screening_notice) return card("Screening needs refresh", "<p>" + escapeHtml(data.screening_notice) + "</p>");
  if (!scr.scores) return "";
  const measured = value => value == null ? "Not evaluated" : fmt(value);
  const outcomes = {ELIGIBLE:["Clears every gate", "good"], FLAGGED:["Misses a gate", "bad"], NOT_EVALUATED:["Not evaluated", "warn"]};
  const missing = '<span class="muted">Not evaluated</span>';
  const current = scr.scores.some(score => score.gate_status);
  const gateDetails = [];
  const columns = (scr.scores.find(score => score.gate_checks?.length)?.gate_checks || []).filter(check => check.operator);
  const comparisonReports = (data.m5_mesh_comparisons || []).map(report => {
    const comparison = report.comparison;
    const changed = new Set(comparison?.changed_checks || []);
    const checks = (comparison?.checks || []).filter(item => changed.has(item.name));
    const baseline = new Map((report.baseline_checks || []).map(item => [item.name, item]));
    return '<p>' + escapeHtml(report.concept_id) + ' · ' +
      (checks.length ? badge("Outcome changed", "warn") + checks.map(item => escapeHtml(
        ' ' + item.name + ' ' + fmt(baseline.get(item.name)?.value, 3) + ' → ' + fmt(item.value, 3) +
        ' ' + item.unit + ' · limit ' + fmt(item.limit) + ' ' + item.unit
      )).join(' ') : '') + ' ' + link(report.file, "Saved mesh sensitivity comparison") + '</p>';
  });
  const rows = scr.scores.map(score => {
    const sensitivity = score.mesh_sensitivity;
    const comparison = new Map((sensitivity?.checks || []).map(check => [check.name, check]));
    const sensitivityLabel = {UNCHANGED:"Outcomes unchanged", OUTCOME_CHANGED:"Outcome changed", NOT_EVALUATED:"Comparison incomplete"};
    const comparisonNote = sensitivity ? '<p>' + escapeHtml(
      fmt(sensitivity.comparison_mesh_size_mm) + ' mm comparison mesh · ' + sensitivityLabel[sensitivity.status]
    ) + '</p>' : "";
    if (score.gate_checks?.length) gateDetails.push('<details data-section="' + escapeHtml(score.concept_id) +
      '"><summary>' + escapeHtml(score.concept_id) + '</summary>' +
      table(["Check", "Value", "Limit", "Margin", "Outcome", ...(sensitivity ? ["Finer mesh"] : [])],
      score.gate_checks.map(check => row([
        escapeHtml(check.name), escapeHtml(check.operator && check.value != null ? fmt(check.value, 5) : check.operator ? "Not evaluated" : "—"),
        escapeHtml(check.operator ? check.operator + " " + fmt(check.limit) + " " + check.unit : "—"),
        escapeHtml(check.margin == null ? "—" : fmt(check.margin, 5) + " " + check.unit),
        escapeHtml(check.status.replaceAll("_", " ")),
        ...(sensitivity ? [escapeHtml(comparison.has(check.name) ?
          (comparison.get(check.name).value == null ? "Not evaluated" :
            fmt(comparison.get(check.name).value, 5) + " " + check.unit + " · " + comparison.get(check.name).status) : "—")] : []),
      ]))) + comparisonNote + (score.gate_notes?.length ? list(score.gate_notes) : "") + "</details>");
    const gates = score.gate_checks || [], failed = gates.filter(check => check.status === "FAIL");
    // The notes name the broken rule and say why later checks were skipped.
    const reasons = [...failed.filter(check => check.operator).map(check => check.name + " " + fmt(check.value) + " " + check.unit + ", must be " + checkLimit(check)),
      ...(score.gate_notes || [])];
    const [outcome, tone] = current ? outcomes[score.gate_status] : score.dfm_pass ? ["No rule broken", "good"] : ["Breaks a rule", "bad"];
    const cells = row([
      conceptName(score.concept_id),
      badge(outcome, tone) + (sensitivity && sensitivity.status !== "UNCHANGED" ? badge(sensitivityLabel[sensitivity.status], "warn") : "") +
        (reasons.length ? '<small class="reason">' + reasons.map(escapeHtml).join("<br>") + "</small>" : ""),
      score.weighted_score == null ? missing : '<strong class="num">' + fmt(score.weighted_score) + "</strong>",
      ...(current ? columns.map(({name}) => {
        const check = gates.find(item => item.name === name);
        return check?.value == null ? missing : '<span class="num' + (check.status === "FAIL" ? ' missed">✕ ' : '">') + fmt(check.value) + "</span>";
      }) : [fmt(score.mass_g), measured(score.coarse_max_von_mises_MPa), measured(score.coarse_vertical_stiffness_kN_mm), measured(score.coarse_first_mode_Hz)]),
    ]);
    return score.concept_id === scr.selected_concept_id ? cells.replace("<tr>", '<tr class="recommended">') : cells;
  });
  const chosen = scr.selected_concept_id;
  return '<div class="card-pair">' + card(scr.recommended_concept_id ? "Recommended: " + shortId(scr.recommended_concept_id) : "No concept clears every gate",
      "<p>" + escapeHtml(scr.selection_rationale) + "</p>" +
      (chosen && chosen !== scr.recommended_concept_id ? "<p>Used in M6 to M8: <strong>" + escapeHtml(chosen) + "</strong>.</p>" : "")) +
    basisCheck(data, "M5", "Is the ranking firm?") + "</div>" +
    card("Comparison", comparisonReports.join("") +
      '<p class="muted">' + (current ? "Quick estimates, used only to compare concepts. The shaded row is the concept M6 to M8 use." :
        "Archived screening matrix. Run M5 again for gate status and margins.") + "</p>" +
      table(["Concept", "Outcome", "Score", ...(current ? columns.map(check => check.name + " (" + check.unit + ")\n" + limitWords(check)) :
        ["CAD mass (g)", "Working stress (MPa)", "Vertical stiffness (kN/mm)", "First mode (Hz)"])], rows)) +
    (gateDetails.length ? disclosure("screening-gates", "Margins and finer-mesh checks", gateDetails.join("")) : "");
}

let selectedDfmeaMode = "";
const dfmeaDrafts = new Map();
const dfmeaDraftKey = itemId => state.run + "/" + itemId;
const dfmeaPriority = {H:"High", M:"Medium", L:"Low", PENDING_REVIEW:"Not set"};

function rememberDfmeaDraft(form) {
  dfmeaDrafts.set(dfmeaDraftKey(form.dataset.item), {revision: form.dataset.revision, fields: new FormData(form)});
}

function dfmeaReviewForm(data, item) {
  const history = data.dfmea_reviews?.[item.item_id] || [];
  const current = history.at(-1);
  const suggestion = data.dfmea_suggestions?.[item.item_id];
  const options = new Map((data.dfmea_evidence_options?.[item.item_id] || [])
    .map(option => [option.id, option.requirements]));
  const records = data.evidence?.records || {};
  const value = key => current ? current[key] : suggestion?.[key] ?? item[key];
  const rating = (key, label) => '<label>' + label + '<input name="' + key +
    '" type="number" min="1" max="10" step="1" value="' + escapeHtml(value(key) ?? "") + '"></label>';
  const linked = (current?.evidence_ids || []).map(id => {
    const record = records[id];
    return record && !options.has(id) ? '<li>' + escapeHtml(record.activity_id) +
      ' · Earlier evidence · ' + link(record.file, "Record") + '</li>' :
      !record ? '<li>Previously linked record is unavailable</li>' : "";
  }).join("");
  const evidenceOptions = [...options].map(([id, requirements]) => {
    const record = records[id];
    if (!record) return "";
    const label = [record.activity_id, record.activity_id === item.linked_dvp_id ? "Detection activity" : "Related requirement",
      requirements.join(", "), record.solver_result?.acceptance_status || record.outcome,
      day(record.recorded_at)].join(" · ").replaceAll("_", " ");
    return '<div class="dfmea-evidence-option"><label><input type="checkbox" name="evidence_ids" value="' +
      escapeHtml(id) + '"' + (current?.evidence_ids.includes(id) ? ' checked' : '') + '> ' + escapeHtml(label) +
      '</label> ' + link(record.file, "Record") + '</div>';
  }).join("");
  const requirements = (item.function_and_req_ids || []).filter(id => data.dvp?.requirements?.[id]);
  return '<section id="dfmea-review-detail" aria-labelledby="dfmea-review-title">' +
    '<h3 id="dfmea-review-title" tabindex="-1">Review ' + escapeHtml(item.item_id) + '</h3>' +
    (!current && suggestion ? callout("warn", "The ratings below are filled in with starting estimates. They become your ratings only when you save. Check each one first.") : "") +
    (suggestion ? '<details class="inspector-part" data-section="dfmea-rating-basis"><summary>Why the starting estimate is ' +
      [suggestion.severity, suggestion.occurrence, suggestion.detection].join(" / ") + ', ' +
      escapeHtml(dfmeaPriority[suggestion.action_priority]).toLowerCase() + ' priority</summary>' +
      list([
        "Severity " + suggestion.severity + " · " + suggestion.severity_reason,
        "Occurrence " + suggestion.occurrence + " · " + suggestion.occurrence_reason,
        "Detection " + suggestion.detection + " · " + suggestion.detection_reason,
      ]) + '<p class="muted">Use these starting estimates for discussion. Use your team’s approved tables and evidence for engineer review.</p></details>' : '') +
    '<form class="inspector-form" id="dfmea-review-form" data-item="' + escapeHtml(item.item_id) +
    '" data-revision="' + (current?.revision || 0) + '">' +
    '<div class="dfmea-ratings">' + rating("severity", "Severity (S)") + rating("occurrence", "Occurrence (O)") +
    rating("detection", "Detection (D)") + '</div>' +
    (suggestion && current ? '<div><button type="button" data-use-dfmea-suggestion>Go back to the starting estimates</button></div>' : '') +
    (current && current.suggested_action_priority !== "PENDING_REVIEW" ?
      '<p class="muted">Priority the published table gives for the saved ratings: ' +
      escapeHtml(dfmeaPriority[current.suggested_action_priority]) + '.</p>' : '') +
    '<div class="dfmea-fields"><label>Action priority, set by the engineer<select name="action_priority">' +
    '<option value="">Not set</option>' +
    ["H", "M", "L"].map(priority => '<option value="' + priority + '"' +
      (current?.action_priority === priority ? " selected" : "") + '>' + dfmeaPriority[priority] + '</option>').join("") +
    '</select></label><label>Priority table used (approved reference)<input name="priority_reference" maxlength="120" value="' +
    escapeHtml(current?.priority_reference || "") + '"></label></div>' +
    '<label>Action<textarea name="action" maxlength="1000" rows="2">' + escapeHtml(current?.action || "") + '</textarea></label>' +
    '<div class="dfmea-fields"><label>Action owner<input name="owner" maxlength="120" value="' +
    escapeHtml(current?.owner || "") + '"></label><label>Due date<input name="due_date" type="date" value="' +
    escapeHtml(current?.due_date || "") + '"></label></div>' +
    '<fieldset class="dfmea-evidence"><legend>Evidence to link</legend><p>Planned detection activity: ' +
    escapeHtml(item.linked_dvp_id || "None") + '</p>' +
    (requirements.length ? '<div class="export-grid">' + requirements.map(id => '<button type="button" data-dfmea-req="' +
      escapeHtml(id) + '">Open ' + escapeHtml(id) + ' in M7</button>').join("") + '</div>' : '') +
    (evidenceOptions || '<p class="muted">No current saved evidence for these requirements.</p>') +
    (linked ? '<ul>' + linked + '</ul>' : '') + '</fieldset>' +
    '<div class="dfmea-fields"><label>Recorded by<input name="reviewer" required maxlength="120" value="' +
    escapeHtml(current?.reviewer || "") + '"></label><label>Review status<select name="review_status">' +
    '<option value="DRAFT">Draft</option><option value="ENGINEER_REVIEWED"' +
    (current?.review_status === "ENGINEER_REVIEWED" ? " selected" : "") + '>Engineer reviewed</option></select></label></div>' +
    '<label>Review notes<textarea name="notes" maxlength="1600" rows="2">' + escapeHtml(current?.notes || "") + '</textarea></label>' +
    '<div class="dialog-actions"><button type="button" data-dfmea-close>Close</button><button class="wb-solve" type="submit">Save review</button></div></form>' +
    (history.length ? '<details><summary>Review history (' + history.length + ')</summary>' +
      list(history.slice().reverse().map(revision => [day(revision.recorded_at), revision.reviewer,
        revision.review_status === "DRAFT" ? "Draft" : "Engineer reviewed",
        [revision.severity, revision.occurrence, revision.detection].map(rating => rating ?? "—").join("/"),
        revision.notes].filter(Boolean).join(" · "))) + '</details>' : '') + '</section>';
}

function renderM6(data) {
  if (!data.dfmea.length) return "";
  const selected = data.dfmea.find(item => item.item_id === selectedDfmeaMode);
  const editable = ["complete", "stopped"].includes(data.status) || ["M6", "M7", "M8"].includes(data.gate);
  const rated = ratedRisks(data);
  const ratings = values => values.every(value => value == null) ? "" : values.map(value => value ?? "–").join(" / ");
  const rows = data.dfmea.map(item => {
    const current = data.dfmea_reviews?.[item.item_id]?.at(-1);
    const start = data.dfmea_suggestions?.[item.item_id] || item;
    const drafted = data.manifest?.project?.approved_lines?.rows?.includes(item.item_id);
    const priority = current?.action_priority;
    const estimate = ratings([start.severity, start.occurrence, start.detection]);
    const open = selected === item;
    return row([
      '<span class="code">' + escapeHtml(item.item_id) + "</span>" + (drafted ? '<small class="muted">AI draft, approved</small>' : ""),
      "<strong>" + escapeHtml(item.failure_mode) + "</strong>" +
        '<details><summary>Effect, cause and controls</summary><dl class="facts">' +
        [["Effect", item.failure_effect], ["Cause", item.failure_cause], ["Prevention", item.prevention_control], ["Detection", item.detection_control],
          ["Linked to", [...item.function_and_req_ids, item.linked_dvp_id].filter(Boolean).join(", ")], ["Characteristic", item.special_characteristic]]
          .map(([name, text]) => "<div><dt>" + name + "</dt><dd>" + escapeHtml(text || "None recorded") + "</dd></div>").join("") + "</dl></details>",
      '<span class="muted">' + escapeHtml(estimate || "None") + (start.action_priority && start !== item ? "<br>" + escapeHtml(dfmeaPriority[start.action_priority]) + " priority" : "") + "</span>",
      current ? "<strong>" + escapeHtml(ratings([current.severity, current.occurrence, current.detection]) || "Not rated") + "</strong>" +
        '<small class="muted">' + escapeHtml([current.review_status === "DRAFT" ? "Draft review" : "Engineer reviewed", current.owner, current.due_date].filter(Boolean).join(" · ")) + "</small>" :
        badge("Not rated", "warn"),
      priority ? badge(dfmeaPriority[priority], priority === "H" ? "bad" : "warn") : '<span class="muted">Not set</span>',
      editable ? '<button type="button" data-dfmea-mode="' + escapeHtml(item.item_id) + '" aria-expanded="' + open + '" aria-label="' +
        (current ? "Edit review of " : "Review ") + escapeHtml(item.item_id) + '">' + (current ? "Edit" : "Review") + "</button>" : "",
    ]) + (open && editable ? '<tr class="review-row"><td colspan="6">' + dfmeaReviewForm(data, item) + "</td></tr>" : "");
  });
  return card(rated + " of " + plural(data.dfmea.length, "risk") + " rated by an engineer",
      "<p>S is severity, O is occurrence and D is detection, each from 1 (best) to 10 (worst). The starting estimates are there to discuss. They are not ratings.</p>" +
      table(["ID", "How it could fail", "Starting estimate\nS / O / D", "Engineer rating\nS / O / D", "Action priority", ""], rows)) +
    basisCheck(data, "M6", "What priority do the starting ratings give?");
}

function evidenceRecord(record, modal, expanded = false) {
  const solver = record.solver_result;
  const checks = (solver?.acceptance_results || []).map(check =>
    check.metric + ": " + (check.value ?? "unavailable") + " " + check.unit + " · limit " +
    check.operator + " " + check.limit + " · " +
    (check.status === "NOT_EVALUATED" ? "Not evaluated — " + check.reason : check.status));
  const measurements = solver ? [
    solver.max_von_mises_MPa == null ? null : "Max von Mises: " + solver.max_von_mises_MPa + " MPa" +
      (solver.acceptance_results?.some(check => check.metric.includes("von_mises")) ? "" : " (no limit set for this value)"),
    solver.max_displacement_mm == null ? null : view().displacement_label + " displacement: " + solver.max_displacement_mm + " mm",
    solver.residual_displacement_mm == null ? null : "Residual displacement after unloading: " + solver.residual_displacement_mm + " mm",
    modal && solver.eigenvalues_hz?.length ? "Frequencies: " + solver.eigenvalues_hz.join(", ") + " Hz" : null,
  ].filter(Boolean) : [];
  const files = [link(record.file, "Evidence record"),
    ...(record.output_files || []).map(file => link(file, file.split(".").pop().toUpperCase() + " output"))];
  const reviewSource = state.data?.evidence?.records[record.source_solver_id];
  if (reviewSource) files.push(link(reviewSource.file, "Linked solver result"));
  if (record.report_url && /^https?:\/\//i.test(record.report_url)) {
    files.push('<a href="' + escapeHtml(record.report_url) + '" target="_blank" rel="noopener noreferrer">Open report</a>');
  }
  const title = escapeHtml(record.activity_id + " · " +
    (record.closes_requirement ? "sign-off requested" : record.outcome.toLowerCase().replaceAll("_", " ")) +
    (record.stale ? " · " + (record.stale_reason || "Earlier plan") : "") + " · " + day(record.recorded_at));
  const observation = escapeHtml(record.observed_result);
  const body =
    '<p>' + escapeHtml([record.recorded_by, record.report_reference].filter(Boolean).join(" · ")) + '</p>' +
    (solver?.completed ? '' : '<p>' + observation + '</p>') +
    '<p>Criterion: ' + escapeHtml(record.criterion) + '</p>' +
    (solver?.completed && solver.acceptance_status === "NOT_CONFIGURED" ? callout("warn", SCREENING_STRESS) :
      String(solver?.engineering_validity).startsWith("EXPLORATORY") ? callout("warn", EXPLORATORY) : "") +
    (solver ? '<p class="muted">Record status: ' + escapeHtml(sentence(solver.engineering_validity) + ". " + sentence(solver.acceptance_status)) + '.</p>' : '') +
    (record.working_load_assembly ? '<p>' + escapeHtml("Assembly review: " +
      record.working_load_assembly.reviewed_by + " · " + record.working_load_assembly.review_reference) + '</p>' : '') +
    (measurements.length ? list(measurements) : '') + (checks.length ? list(checks) : '') +
    '<div class="export-grid">' + files.join("") + '</div>' +
    (solver?.completed && observation ? '<details><summary>CalculiX log</summary><pre>' + observation + '</pre></details>' : '');
  return expanded ? '<h3>' + title + '</h3>' + body : '<details><summary>' + title + '</summary>' + body + '</details>';
}

let selectedEvidenceRequirement = "";

function requirementEvidence(data, reqId) {
  const register = data.evidence;
  const entry = register?.requirements[reqId];
  const records = (entry?.record_ids || []).map(id => register.records[id]).filter(Boolean);
  const criteria = (entry?.criteria || []).map(item => row([
    escapeHtml(item.activity_id) + (item.required === false ? "<br>" + badge("Screening only", "warn") : ""),
    escapeHtml(item.operator ? checkName({metric: item.text, unit: item.unit}) : item.text.replaceAll("_", " ")),
    escapeHtml(item.operator ? item.operator + " " + item.limit + " " + item.unit : "—"),
    escapeHtml(item.result?.value != null ? fmt(item.result.value, 6) + " " + item.result.unit :
      (register.records[item.record_id]?.source === "REPORT" ? register.records[item.record_id].observed_result : "—")),
    escapeHtml(item.status === "RERUN_NEEDED" ? "Rerun needed" :
      item.status === "NOT_EVALUATED" ? "Not evaluated — " + item.result.reason :
      sentence(item.status) + (item.status === "FAILED" && !register.records[item.record_id]?.criterion_id ? ", reported for the whole activity" : "") + (item.result ?
        (item.required === false ? ", screening number " : ", number ") + ({PASS: "meets its limit", FAIL: "misses its limit"}[item.result.status] || sentence(item.result.status)) : "")),
    item.record_id ? link(register.records[item.record_id].file, "Evidence record") : "—",
  ]));
  const modalActivities = new Set(data.dvp.cae_load_cases.filter(item => item.analysis_type === "modal").map(item => item.dvp_id));
  const source = data.dvp.requirements[reqId];
  const wording = view().requirement_wording?.[reqId];
  const assumed = (wording?.assumptions || []).map(item => '<li>' + escapeHtml(item.id + " · " + item.topic + ": " + item.value) + '</li>');
  if (wording?.assumed_value) assumed.push('<li>The document marks a value in this requirement as assumed.</li>');
  const latest = records.find(record => !record.stale && record.outcome !== "CANCELLED");
  const history = records.filter(record => record !== latest);
  return '<h3 id="rtm-evidence-title" tabindex="-1">' + escapeHtml(reqId) + '</h3>' +
    (wording ? '<p>' + escapeHtml(wording.text) + '</p>' + (assumed.length ? '<p><strong>Rests on assumptions</strong></p><ul>' +
      assumed.join("") + '</ul>' : "") : "") +
    (source ? '<p class="muted">Requirements document, section ' + escapeHtml(source.section) + ' · Priority ' + escapeHtml(source.priority) +
      (wording ? ' · Source ' + escapeHtml(wording.source) : "") + '</p>' : "") +
    (criteria.length ? table(["Activity", "Criterion", "Limit", "Result", "Status", "Evidence"], criteria) : "") +
    (latest ? '<h3>Latest evidence</h3>' + evidenceRecord(latest, modalActivities.has(latest.activity_id), true) : "") +
    (history.length ? '<details><summary>Earlier attempts (' + history.length + ')</summary>' +
      history.map(record => evidenceRecord(record, modalActivities.has(record.activity_id))).join("") + '</details>' : "");
}

function verificationActivities(dvp) {
  return [...(dvp.physical_tests || []), ...(dvp.planned_verification || []), ...(dvp.cae_load_cases || [])];
}

const probesOf = (activity, kind) => (activity?.probes || []).filter(probe => probe.kind === kind).map(probe => probe.name);

function screeningActivity(activity) {
  return activity?.verification_type === "CAE" && ["PARTIAL", "INCOMPLETE"].includes(activity.acceptance_status);
}

function verificationCriterion(activity) {
  const note = view().case_notes[activity.dvp_id];
  if (note) return note;
  return (screeningActivity(activity) ? "Screening only. Verification target: " : "") + activity.acceptance_criterion;
}

function verificationForm(data) {
  if (data.status !== "complete") return "";
  const options = verificationActivities(data.dvp).map(activity => '<option value="' + escapeHtml(activity.dvp_id) + '">' +
    escapeHtml(activity.dvp_id + " · " + activity.name) + '</option>').join("");
  if (!options) return "";
  return disclosure("report", "Record a test or analysis report", '<form class="inspector-form" id="evidence-form">' +
    '<label>Activity<select name="activity_id" required><option value="">Choose an activity</option>' + options + '</select></label>' +
    '<label>Requirement<select name="requirement_id" required><option value="">Choose an activity first</option></select></label>' +
    '<label>Acceptance criterion<select name="criterion_id"><option value="">Whole activity report</option></select></label>' +
    '<p id="evidence-criterion" class="muted"></p>' +
    '<label>Outcome<select name="outcome"><option value="EVALUATED">Evaluated</option><option value="PASSED">Passed</option>' +
    '<option value="FAILED">Failed</option><option value="BLOCKED">Blocked</option>' +
    '<option value="NOT_APPLICABLE" disabled>Not applicable</option></select></label>' +
    '<label>Recorded by<input name="recorded_by" required maxlength="300"></label>' +
    '<label>Report ID or file reference<input name="report_reference" required maxlength="300"></label>' +
    '<label>Report URL (optional)<input name="report_url" type="url" maxlength="2000"></label>' +
    '<label>Measured result and limit, or reason the criterion does not apply<textarea name="observed_result" required maxlength="4000"></textarea></label>' +
    '<label><input name="closes_requirement" type="checkbox" disabled> I reviewed the linked criterion evidence and sign off this requirement.</label>' +
    '<p id="evidence-sign-off-status" class="muted" aria-live="polite"></p>' +
    '<button type="submit">Save evidence</button></form>');
}

function renderM7(data) {
  const dvp = data.dvp;
  if (!dvp.cae_load_cases) return "";
  function loadCases(title, cases) {
    return disclosure(title, title + " (" + cases.length + ")", table(["Case", "Test", "Acceptance criterion", "Requirements"], cases.map(item => row([
      escapeHtml(item.load_case_id), escapeHtml(item.name) +
        '<details><summary>Setup</summary>' +
        list([item.analysis_type, "Fixture: " + item.fixture_tags.join(", "), "Load target: " + item.load_target_tag,
          ...(item.force_vector_N.some(Boolean) ? ["Force (N): " + item.force_vector_N.join(", ")] : []),
          ...(item.unload_after_load ? ["Unload step: remove the applied force and measure residual displacement at the loaded reference."] : []),
          ...(item.moment_vector_Nm.some(Boolean) ? ["Moment (N·m): " + item.moment_vector_Nm.join(", ")] : []),
          "Samples: " + (item.sample_size || "To be confirmed"), "Instrumentation: " + (item.instrumentation.join(", ") || "-"),
          ...(item.modeling_limitations || [])]) +
        "</details>", escapeHtml(verificationCriterion(item)), escapeHtml(item.req_ids.join(", ")),
    ]))));
  }
  const planned = dvp.planned_verification || [];
  const requirements = Object.entries(dvp.requirements || {});
  const register = data.evidence || {requirements: {}, records: {}};
  const statusTone = {PASSED:"good", FAILED:"bad", BLOCKED:"warn", EVALUATED:"info", RERUN_NEEDED:"warn"};
  const statusName = status => status === "PASSED" ? "Signed off" : sentence(status);
  const counts = requirementCounts(data);
  const hasEvidence = id => Boolean(register.requirements[id]?.record_ids.length);
  const orderedRequirements = requirements.slice().sort(([left], [right]) => Number(hasEvidence(right)) - Number(hasEvidence(left)));
  const initialRequirement = hasEvidence(selectedEvidenceRequirement) ? selectedEvidenceRequirement :
    (requirements.some(([id]) => id === selectedEvidenceRequirement) ? selectedEvidenceRequirement :
      (orderedRequirements.find(([id]) => hasEvidence(id)) || orderedRequirements[0])?.[0]);
  const rtmRows = orderedRequirements.map(([id]) => {
    const evidence = register.requirements[id] || {status: "PLANNED", record_ids: []};
    const worded = view().requirement_wording?.[id];
    return row(['<button type="button" class="req-button" data-rtm-evidence="' + escapeHtml(id) +
        '" aria-controls="rtm-evidence" aria-pressed="' + (id === initialRequirement) + '"><strong>' + escapeHtml(id) + "</strong>" +
        (worded ? '<span class="rtm-wording">' + escapeHtml(worded.text) + "</span>" : "") +
        '<span class="rtm-activities">' + escapeHtml((dvp.rtm_links[id] || []).join(", ")) + "</span></button>",
      badge(statusName(evidence.status), statusTone[evidence.status] || ""),
    ]).replace("<tr>", '<tr data-req="' + escapeHtml(id) + '" data-status="' + escapeHtml(evidence.status) + '">');
  });
  const legacyNote = requirements.length ? "" :
    card("Saved verification plan", "<p>This run predates the requirements audit. Start a new run to generate the current plan.</p>");
  const testSheet = dvp.physical_tests?.some(item => item.dvp_id === view().rig_test) && requirements.length ?
    card("Working-load rig test", '<a class="button" href="' + base() +
      '/working-load-test-sheet">Download draft test sheet</a>') : "";
  return legacyNote + (requirements.length ? card(counts.PASSED + " of " + plural(counts.total, "requirement") + " signed off",
      "<p>Evaluated means a result is on record. It is not a pass, and an engineer still has to sign the requirement off.</p>" +
      '<div class="rtm-filters"><label>Search requirements or tests<input id="rtm-search" type="search" value="' +
      escapeHtml(rtmQuery) + '"></label><label>Status<select id="rtm-status"><option value="">All (' + counts.total + ")</option>" +
      ["PLANNED", "EVALUATED", "PASSED", "FAILED", "BLOCKED", "RERUN_NEEDED"].map(status =>
        '<option value="' + status + '"' + (rtmStatus === status ? ' selected' : '') + '>' + statusName(status) + " (" + (counts[status] || 0) + ")</option>").join("") +
      '</select></label><output id="rtm-count" aria-live="polite"></output></div>' +
      '<div class="rtm-split"><div class="rtm-list">' + table(["Requirement", "Status"], rtmRows) + "</div>" +
      '<section class="rtm-evidence" id="rtm-evidence" aria-labelledby="rtm-evidence-title"' + (initialRequirement ? "" : " hidden") + '>' +
      (initialRequirement ? requirementEvidence(data, initialRequirement) : "") + "</section></div>") + verificationForm(data) : "") +
    basisCheck(data, "M7", "What can the samples show?") + loadCases(view().cases_title, dvp.cae_load_cases) + loadCases("Physical test plans", dvp.physical_tests) +
    (planned.length ? disclosure("planned", "Additional verification (" + planned.length + ")", table(["Activity", "Scope", "Acceptance criterion", "Requirements"],
      planned.map(item => row([escapeHtml(item.dvp_id + " · " + item.name), escapeHtml(item.scope.replaceAll("_", " ")),
        escapeHtml(item.acceptance_criterion), escapeHtml(item.req_ids.join(", "))])))) : "") + testSheet;
}

function filterRtm() {
  const rows = [...$("stage-content").querySelectorAll("[data-req]")];
  if (!rows.length) return;
  const query = rtmQuery.trim().toLowerCase();
  let matches = 0;
  for (const row of rows) {
    row.hidden = !((!rtmStatus || row.dataset.status === rtmStatus) && row.textContent.toLowerCase().includes(query));
    if (!row.hidden) matches += 1;
  }
  $("rtm-count").textContent = matches ? matches + " of " + rows.length + " shown" : "No match. Clear the search or choose another status.";
}

function solveActive(data) {
  return ["RUNNING", "CANCELLING"].includes(data?.solve_queue?.status);
}

function updateSolveElapsed() {
  document.querySelectorAll("[data-solve-started]").forEach(el => {
    el.textContent = fmt(Math.max(0, (Date.now() - Date.parse(el.dataset.solveStarted)) / 1000), 0) + " s";
  });
}

function renderSolveBatch(data) {
  const managed = Boolean(data.solve_queue?.id);
  const batch = managed ? data.solve_queue : data.solve_batch;
  if (!batch?.decks?.length) return "";
  const done = batch.decks.filter(item => !["RUNNING", "QUEUED"].includes(item.status));
  const converged = done.filter(item => item.status === "CONVERGED").length;
  const cases = new Map(data.dvp.cae_load_cases.map(item => [item.dvp_id, item]));
  const records = data.evidence?.records || {};
  const requirements = data.evidence?.requirements || {};
  const rows = batch.decks.map(item => {
    const record = records[item.record_id];
    const result = record?.solver_result;
    const activity = cases.get(item.activity_id);
    const metrics = [];
    if (record?.stale) metrics.push(record.stale_reason || "Earlier model");
    if (result?.completed) {
      if (result.max_von_mises_MPa != null) metrics.push("Peak stress " + fmt(result.max_von_mises_MPa) + " MPa" +
        (result.acceptance_results?.some(check => check.metric.includes("von_mises")) ? "" : " (no limit set, not a strength result)"));
      if (result.displacement_vector_mm) {
        const axes = (activity?.force_vector_N || []).flatMap((force, axis) => force ? [axis] : []);
        for (const axis of axes.length ? axes : [2]) {
          metrics.push(view().displacement_label + " " + "XYZ"[axis] + " " + fmt(result.displacement_vector_mm[axis], 6) + " mm");
        }
      }
      if (result.residual_displacement_mm != null) {
        const residualNames = ["residual_displacement_mm", ...probesOf(activity, "residual_displacement")];
        const residualCheck = result.acceptance_results?.find(check => residualNames.includes(check.metric));
        const status = residualCheck?.status === "NOT_EVALUATED" ? " · Not evaluated (elastic model)" : "";
        metrics.push("Residual " + fmt(result.residual_displacement_mm, 6) + " mm" + status);
      }
      if (activity?.analysis_type === "modal" && result.eigenvalues_hz?.length) {
        metrics.push("First mode " + fmt(result.eigenvalues_hz[0], 3) + " Hz");
      }
      for (const check of result.acceptance_results || []) {
        if ((check.metric.includes("stiffness") || probesOf(activity, "stiffness").includes(check.metric)) && check.value != null) {
          metrics.push(check.metric.replace(/_kN_mm$/, "").replaceAll("_", " ").replace(/^./, letter => letter.toUpperCase()) + " " +
            fmt(check.value) + " " + check.unit);
        }
      }
    } else if (item.detail) {
      metrics.push(item.detail.trim().split(/\r?\n/).filter(Boolean).slice(-4).join(" "));
    }
    const rtm = (cases.get(item.activity_id)?.req_ids || []).map(id =>
      '<button type="button" data-batch-req="' + escapeHtml(id) + '">' +
      escapeHtml(id + " · " + (requirements[id]?.status || "PLANNED").toLowerCase().replaceAll("_", " ")) + "</button>").join("");
    const elapsed = item.status === "RUNNING" && item.started_at ?
      '<br><span data-solve-started="' + escapeHtml(item.started_at) + '"></span>' :
      item.elapsed_s != null ? "<br>" + fmt(item.elapsed_s, 0) + " s" : "";
    const links = [record ? link(record.file, "Evidence") : "",
      item.log_file ? link(item.log_file, "Solver log") : ""].filter(Boolean);
    (item.attempts || []).forEach((attempt, index) => {
      if (attempt.log_file && attempt.log_file !== item.log_file) {
        links.push(link(attempt.log_file, "Attempt " + (index + 1) + " log"));
      }
    });
    return row([
      escapeHtml(item.activity_id) + "<br>" + escapeHtml(item.solver || ""),
      badge(item.status.replaceAll("_", " "), item.status === "CONVERGED" ? "good" :
        ["RUNNING", "QUEUED", "CANCELLED", "INTERRUPTED"].includes(item.status) ? "warn" : "bad") + elapsed,
      metrics.length ? list(metrics) : "—",
      '<div class="export-grid">' + rtm + "</div>",
      links.length ? links.join("<br>") : "—",
    ]);
  });
  const cancelled = done.filter(item => item.status === "CANCELLED").length;
  const status = badge(batch.status === "CANCELLED" ? "Cancelled" :
    converged + " converged · " + (done.length - converged - cancelled) + " incomplete",
    converged === batch.decks.length ? "good" : "warn");
  if (managed) {
    const cancel = batch.status === "RUNNING" ? '<button type="button" data-solve-action="cancel">Cancel queue</button>' : "";
    const resume = ["CANCELLED", "INTERRUPTED"].includes(batch.status) && batch.decks.some(
      item => ["QUEUED", "CANCELLED", "INTERRUPTED"].includes(item.status)) ?
      '<button type="button" data-solve-action="resume">Resume unfinished cases</button>' : "";
    return card("CalculiX queue", '<div class="rtm-actions" role="status">' +
      badge(batch.status.replaceAll("_", " "), solveActive(data) ? "warn" : "neutral") +
      '<span>' + converged + ' of ' + batch.decks.length + ' converged</span></div>' +
      '<div class="rtm-actions">' + cancel + resume + '</div>' +
      table(["Activity", "Solver status", "Results", "Current RTM status", "Evidence and logs"], rows) +
      link("m8_cae/solve_queue.json", "Download queue summary"));
  }
  return disclosure("batch", "CalculiX batch results",
    table(["Activity", "Solve", "Results", "Current RTM status", "Evidence"], rows) +
    link("m8_cae/solve_batch.json", "Download batch summary") +
    '<p class="muted">The batch used exploratory material and fixture assumptions.</p>', status);
}

function renderM8(data) {
  const mesh = data.mesh;
  if (!mesh.element_type) return "";
  const readiness = data.working_load_readiness;
  const assembly = data.working_load_assembly;
  const assemblyRegistration = !assembly && readiness?.status === "ASSEMBLY_REQUIRED" &&
    data.status === "complete" && !solveActive(data) ?
    '<p>Save the deck and its flat includes under <code>m8_cae/working_load_assembly</code> in this run. Name the main deck <code>working_load.inp</code>.</p>' +
    '<form class="inspector-form" id="working-load-assembly-form">' +
    '<label>Reviewing engineer<input name="reviewer" required maxlength="100"></label>' +
    '<label>Assembly review reference<input name="reference" required maxlength="300"></label>' +
    '<label><input type="checkbox" name="confirmed" required> ' + escapeHtml(view().assembly_confirmation) + '</label>' +
    '<button type="submit">Register reviewed assembly</button></form>' : "";
  const inputGroups = view().input_groups;
  const readinessCard = readiness ? disclosure("readiness", "What the working-load check still needs",
    '<p>' + (readiness.selected_nominal_mm == null ? "" : "Nominal sheet " + fmt(readiness.selected_nominal_mm) + " mm") +
    (readiness.minimum_mm == null ? "" : " · Minimum sheet " + fmt(readiness.minimum_mm) + " mm") + '</p>' +
    Object.entries(readiness.missing).map(([group, issues]) =>
      '<h3>' + escapeHtml(inputGroups[group]) + '</h3>' + list(issues)).join("") +
    (assembly ? '<p>Reviewed by ' + escapeHtml(assembly.reviewed_by) + ' · ' + escapeHtml(assembly.review_reference) +
      '</p>' + link("m8_cae/working_load_assembly/review.json", "Assembly review") :
      '<p>' + escapeHtml(readiness.assembly_required) + '</p>' + assemblyRegistration),
    badge(assembly ? "Reviewed assembly ready" :
      readiness.status === "INPUTS_MISSING" ? plural(Object.values(readiness.missing).flat().length, "input") + " missing" : "Assembly review pending", assembly ? "good" : "warn")) : "";
  const decks = data.files.filter(f => /^m8_cae\/[^/]+\.inp$/.test(f) && !/_(mesh|sets)\.inp$/.test(f));
  const preflight = data.preflight || {};
  const checks = preflight.decks || [];
  const preflightLabels = {PASS: "Pass", FAIL: "Fail", STALE: "Recheck needed", NOT_CHECKED: "Not checked"};
  const preflightCounts = [preflight.passed + " passed", preflight.failed + " failed"];
  if (preflight.stale) preflightCounts.push(preflight.stale + " need recheck");
  if (preflight.unchecked) preflightCounts.push(preflight.unchecked + " not checked");
  const preflightCard = card("Check of the solver files", '<div class="rtm-actions">' +
    (checks.length ? badge(preflightCounts.join(" · "), preflight.failed ? "bad" :
      preflight.stale || preflight.unchecked ? "warn" : "good") :
      '<span class="muted">Not checked yet</span>') +
    (["running", "awaiting_review"].includes(data.status) ? "" : '<button type="button" data-m8-preflight>Check again</button>') +
    '</div>' + (checks.length ? '<details data-section="preflight"><summary>Result for each file</summary><p class="muted">Checked ' +
      escapeHtml(day(preflight.checked_at)) + '</p>' + table(["Activity", "Deck", "Status", "Findings"], checks.map(item => row([
        escapeHtml(item.activity_id), escapeHtml(item.deck),
        badge(preflightLabels[item.status], item.status === "PASS" ? "good" : item.status === "FAIL" ? "bad" : "warn"),
        item.issues.length ? list(item.issues) : "—",
      ]))) + link("m8_cae/preflight_report.json", "Download preflight report") + '</details>' : ""));
  const solvable = (data.dvp.cae_load_cases || []).filter(item =>
    (assembly && item.unload_after_load) ||
    decks.includes("m8_cae/" + mesh.concept_id + "_" + item.load_case_id + ".inp"));
  const solveForm = data.status === "complete" && !solveActive(data) && data.solve_batch?.status !== "RUNNING" && data.dvp.requirements && solvable.length ?
    disclosure("solve-case", "Run CalculiX", '<form class="inspector-form" id="evidence-solve-form">' +
      '<label>Load case<select name="activity_id">' + solvable.map(item =>
        '<option value="' + escapeHtml(item.dvp_id) + '">' + escapeHtml(item.name) + '</option>').join("") +
      '<option value="">All saved cases</option></select></label>' +
      '<p class="muted">Solving uses this computer. One linear case takes minutes, and all cases together can take hours.</p>' +
      '<label><input name="allow_exploratory" type="checkbox"> Use the nominal deck for an exploratory solve</label>' +
      '<button class="wb-solve" type="submit">Start solving</button></form>') : "";
  return '<div id="solve-queue-display">' + renderSolveBatch(data) + '</div>' +
    solverCard(data) + readinessCard + solveForm + preflightCard +
    disclosure("mesh-quality", "Mesh quality · " + mesh.concept_id, '<div class="metrics">' + [
      metric("Nodes", fmt(mesh.node_count)), metric(mesh.element_type + " elements", fmt(mesh.element_count)),
      metric("Lowest element quality (SICN)", fmt(mesh.min_jacobian, 4)), metric("Highest aspect ratio (estimate)", fmt(mesh.max_aspect_ratio)),
    ].join("") + "</div>" + (mesh.sop_deviations.length ? list(mesh.sop_deviations) : ""),
    badge(mesh.sop_compliant ? "Mesh checks met" : "Mesh checks missed", mesh.sop_compliant ? "good" : "bad")) +
    disclosure("deck-exports", "Solver files to download (" + decks.length + " load cases)",
      '<p class="muted">Keep the mesh and node-set files in the same folder as each load case file.</p>' +
      fileList([...decks, ...data.files.filter(file => /^m8_cae\/[^/]+(?:_mesh\.inp|_sets\.inp|mesh_report\.json)$/.test(file))]));
}

function renderAudit(data) {
  const groups = Map.groupBy(data.files, file => file.includes("/") ? file.split("/")[0] : "run");
  const names = {run: "Run records", m4_concepts: "M4 concepts", m5_screening: "M5 screening", m6_dfmea: "M6 risks", m7_dvp: "M7 verification plan",
    m8_cae: "M8 simulation", verification_evidence: "Evidence and solver output"};
  return card("What each stage did", data.audit.length ? table(["Stage", "Operation", "Saved in"], data.audit.map(entry => row([
    escapeHtml(entry.module_id), escapeHtml(sentence(entry.step_name).replace(/\b(dfm|dvp|rtm|dfmea|aiag|vda)\b/gi, word => word.toUpperCase())),
    '<span class="code">' + escapeHtml(entry.output_path) + "</span>",
  ]))) : '<p class="muted">Stages appear here as they finish.</p>') +
    (data.log ? disclosure("console", "Pipeline console", "<pre tabindex=\"0\">" + escapeHtml(data.log) + "</pre>") : "") +
    [...groups].map(([folder, files]) => disclosure("files-" + folder, (names[folder] || folder) + " (" + files.length + ")", fileList(files))).join("") +
    '<p><a class="button" href="' + base() + '/requirements" target="_blank" rel="noopener">Open the requirements data</a></p>';
}

function reviewPanel(stage) {
  const history = state.data?.reviews[stage] || [];
  const atGate = state.data?.gate === stage;
  if (!stageAudit(stage) || (["running", "awaiting_review"].includes(state.data?.status) && !atGate)) return "";
  const historyHtml = history.length ? '<details><summary>Review history (' + history.length + ')</summary><ul>' +
    history.slice().reverse().map(review => "<li>" + escapeHtml(
      review.engineer + " · " + review.decision.replace("_", " ") + " · " + day(review.timestamp)
    ) + (review.notes ? "<br>" + escapeHtml(review.notes) : "") + "</li>").join("") + "</ul></details>" : "";
  const conceptSelect = atGate && stage === "M5" ? '<label>Concept for M6 and M8<select name="selected_concept">' +
    state.data.screening.scores.map(score => '<option value="' + escapeHtml(score.concept_id) + '">' +
      escapeHtml(score.concept_id) + '</option>').join("") + '</select></label>' : "";
  const reviewContext = stage === "M5" ? '<p>Use the notes to disposition any mesh-sensitivity finding for the selected concept.</p>' :
    stage === "M6" ? '<p>Complete the workshop ratings and engineer Action Priority for each failure mode before recording approval.</p>' : "";
  const form = historyHtml + reviewContext + '<form class="inspector-form" id="review-form">' +
    '<label>Engineer name<input required maxlength="100" name="engineer"></label>' +
    '<label>Decision<select name="decision"><option value="reviewed">' + (atGate ? "Proceed" : "Reviewed") +
    '</option><option value="needs_changes">Needs changes</option></select></label>' + conceptSelect +
    '<label>Notes<textarea name="notes" maxlength="1000"></textarea></label><div class="rtm-actions"><button class="wb-solve" type="submit">' +
    (atGate ? "Save decision" : "Save review") + '</button>' +
    (atGate ? '<button type="button" class="danger" data-stop-run>End this run</button>' : "") + '</div></form>';
  return atGate ? card("Engineer decision required", form) : disclosure("review", "Record an engineer review of " + stage, form);
}


// Where a stage stands, in words. A finished stage only means its files exist, so no stage is ever shown in green.
function stageStatus(id) {
  const data = state.data;
  if (!data) return ["", ""];
  if (data.gate === id) return ["Waiting for your review", "warn"];
  if (id === "audit") return [plural(data.files.length, "file"), ""];
  if (isVerificationStage(id)) return verification.status(id);
  if (lastReview(id)?.decision === "needs_changes") return ["Changes requested", "bad"];
  if (stageAudit(id)?.deterministic_checks_passed === false) return ["Checks flagged", "bad"];
  if (id === "M8" && solveActive(data)) return ["Solving", "warn"];
  if (id === "M4" && data.concepts.length) {
    const broken = data.concepts.filter(item => !item.dfm.passed).length;
    return [plural(data.concepts.length, "concept") + (broken ? ", " + broken + " break a rule" : ""), ""];
  }
  if (id === "M5" && data.screening.scores?.length) {
    const eligible = data.screening.scores.filter(score => score.gate_status ? score.gate_status === "ELIGIBLE" : score.dfm_pass).length;
    return [eligible + " of " + data.screening.scores.length + " clear the gates", ""];
  }
  if (id === "M6" && data.dfmea.length) return [ratedRisks(data) + " of " + data.dfmea.length + " rated", ""];
  if (id === "M7" && data.dvp.requirements) {
    const counts = requirementCounts(data);
    return [counts.PASSED + " of " + counts.total + " signed off", ""];
  }
  if (id === "M8" && data.mesh.concept_id) {
    const {cases, checks, exploratory} = solverResults(data), met = checks.filter(check => check.status === "PASS").length;
    if (!cases.length) return ["Not solved", ""];
    return [met + " of " + checks.length + " meet limits" + (exploratory ? ", exploratory" : ""), checks.some(check => check.status === "FAIL") ? "bad" : ""];
  }
  return stageAudit(id) ? ["Finished", ""] : [unfinished(data) ? "Not ready yet" : "No output", ""];
}
const unfinished = data => ["running", "awaiting_review"].includes(data?.status);
function renderNav() {
  const tab = (id, title, status, tone, current) => '<button data-stage="' + id + '" title="' + escapeHtml(title + (status ? ": " + status : "")) + '"' + (current ? ' aria-current="page"' : "") + "><strong>" +
    escapeHtml(title) + '</strong><small class="' + tone + '">' + escapeHtml(status) + "</small></button>";
  const html = tab("overview", "Overview", state.data?.concepts.length ? "Shape and results" : "", "", !state.drawer) +
    Object.entries(STAGES).map(([id, [, label]]) => tab(id, (id === "audit" ? "" : id + " ") + label, ...stageStatus(id), state.drawer && state.stage === id)).join("");
  const nav = $("stage-nav");
  if (nav.dataset.html === html) return;
  const focused = nav.contains(document.activeElement) ? document.activeElement.dataset.stage : "";
  nav.innerHTML = nav.dataset.html = html;
  if (focused) nav.querySelector('[data-stage="' + focused + '"]').focus();
}
// The address names the run and the stage, so a page can be reloaded, shared or reached with Back.
const newEntry = () => history.pushState(null, "", location.href);
function saveAddress() {
  const query = new URLSearchParams({run: state.run, ...(state.drawer ? {stage: state.stage} : {})});
  const address = "/?" + query;
  if (state.run && address !== location.pathname + location.search) history.replaceState(null, "", address);
  $("basis-link").href = "/basis" + (state.run ? "?run=" + enc(state.run) : "");
  $("workbench-home").href = "/" + (state.run ? "?run=" + enc(state.run) : "");
  document.title = (state.drawer ? STAGES[state.stage][0] + " · " : "") + "VAIPER Workbench";
}
function renderDrawer(background = false) {
  const {stage,data} = state;
  const key = state.run + "/" + stage;
  const downstream = state.drawer && isVerificationStage(stage);
  syncStagePanels();
  if (background && drawerKey === key && document.activeElement.closest?.("#stage-body")) {
    const queueDisplay = $("solve-queue-display");
    if (stage === "M8" && data?.solve_queue?.id && queueDisplay) {
      const focusedAction = document.activeElement.dataset.solveAction;
      if (!queueDisplay.contains(document.activeElement) || focusedAction) {
        queueDisplay.innerHTML = renderSolveBatch(data);
        if (focusedAction) {
          const control = queueDisplay.querySelector('[data-solve-action="' + focusedAction + '"]');
          (control || $("stage-title"))?.focus();
        }
      }
      updateSolveElapsed();
    }
    drawerPending = true;
    return;
  }
  drawerPending = false;
  renderNav();
  $("design-pane").hidden = !state.drawer;
  $("workspace").hidden = state.drawer;
  if (!state.drawer) return;
  const body = $("stage-body");
  const opened = drawerKey === key ? [...body.querySelectorAll("details[data-section][open]")] : [];
  const openIds = new Set(opened.map(item => item.dataset.section));
  $("stage-title").textContent = (stage === "audit" ? "" : stage + " · ") + STAGES[stage][0];
  $("stage-intro").textContent = STAGES[stage][2];
  const ids = Object.keys(STAGES), next = ids[ids.indexOf(stage) + 1];
  $("stage-next").innerHTML = next ? '<button data-stage="' + next + '">Next: ' + escapeHtml((next === "audit" ? "" : next + " ") + STAGES[next][1]) + "</button>" : "";
  if (downstream) {
    $("stage-review").innerHTML = "";
    if (drawerKey !== key) $("main").scrollTop = 0;
    drawerKey = key;
    return;
  }
  const showStage = {M4:renderM4,M5:renderM5,M6:renderM6,M7:renderM7,M8:renderM8,audit:renderAudit}[stage];
  const content = $("stage-content");
  content.innerHTML = (data && showStage(data)) || card(unfinished(data) ? "Not ready yet" : "No output for this stage",
    '<p class="muted">' + (unfinished(data) ? "This page fills in when the stage finishes." : "This run has nothing saved here. Choose Run M4–M8 to make a new run.") + "</p>");
  const review = $("stage-review");
  review.innerHTML = reviewPanel(stage);
  if (data?.gate === stage) body.prepend(review);
  else body.append(review);
  body.querySelectorAll("details[data-section]").forEach(item => { item.open = openIds.has(item.dataset.section); });
  if (drawerKey !== key) $("main").scrollTop = 0;
  drawerKey = key;
  if (stage === "M7") filterRtm();
  if (stage === "M8") updateSolveElapsed();
  if (stage === "M6" && $("dfmea-review-form")) {
    const form = $("dfmea-review-form");
    const draft = dfmeaDrafts.get(dfmeaDraftKey(form.dataset.item));
    if (draft && draft.revision === form.dataset.revision) {
      for (const input of form.elements) {
        if (input.type === "checkbox") input.checked = draft.fields.getAll(input.name).includes(input.value);
        else if (input.name && draft.fields.has(input.name)) input.value = draft.fields.get(input.name);
      }
    }
  }
}
function render(background = false) {
  controls();
  const status=state.data?.status||"ready", node=$("run-status");
  const label = {complete:"M4–M8 complete",running:"Running",failed:"Run failed",interrupted:"Run interrupted",
    stopped:"Stopped",awaiting_review:"Awaiting review"}[status]||"Ready";
  const statusText = state.data?.gate ? state.data.gate + " · " + label : label;
  if (node.textContent !== statusText) node.textContent = statusText;
  node.className=["running","awaiting_review"].includes(status)?"warn":
    ["failed","interrupted"].includes(status)?"bad":"";
  renderCanvas();
  renderCore();
  renderMetrics();
  renderDrawer(background);
  saveAddress();
}
async function selectRun(id, explicit=true) {
  if (!id) { render(); return; }
  if (explicit) {
    clearDraft();
    selectedEvidenceRequirement = "";
    selectedDfmeaMode = "";
    rtmQuery = rtmStatus = "";
    state.run=id;
    syncStagePanels();
    state.data=null;
    state.concept="";
    message();
  }
  const data=await api("/api/runs/"+enc(id));
  if (state.run!==id) return;
  if (JSON.stringify(state.data)===JSON.stringify(data)) {
    if (solveActive(data)) updateSolveElapsed();
    if (drawerPending && !document.activeElement.closest?.("#stage-body")) renderDrawer(true);
    return;
  }
  const previous=state.data;
  state.data=data;
  if (!currentConcept()) {
    state.concept=data.concept||data.screening.selected_concept_id||(data.concepts[0]&&conceptId(data.concepts[0]))||"";
  }
  if (data.gate&&data.gate!==previous?.gate) {
    state.stage=data.gate;
    state.drawer=true;
  }
  if (data.status==="failed"&&previous?.status!=="failed") message("This run failed. The Files page has the log.");
  if (data.status === "stopped" && noticeSource === "stop") done("Run ended at the review.");
  render(!explicit && data.gate === previous?.gate);
  if (solveActive(data)) updateSolveElapsed();
  if (data.gate && data.gate !== previous?.gate) $("stage-title").focus();
}
async function sync() {
  if (syncing||busy||Date.now()<nextPoll) return;
  syncing=true;
  try {
    state.runs=await api("/api/runs");
    const choice=state.runs.find(r=>["running","awaiting_review"].includes(r.status))||
      state.runs.find(r=>r.status==="complete")||state.runs[0];
    const asked = new URLSearchParams(location.search), wanted = state.runs.find(run => run.id === asked.get("run"));
    if (!state.run && (wanted || choice)) {
      if (STAGES[asked.get("stage")]) Object.assign(state, {stage: asked.get("stage"), drawer: true});
      if (asked.get("run") && !wanted) message("The run in this address was not found, so another run is shown.");
      await selectRun((wanted || choice).id);
    }
    else if (state.run) await selectRun(state.run,false);
    else render();
    if (state.run) await verification.refresh();
    if (state.run) await engineeringReview.refresh();
    controls();
    if (noticeSource === "connection") message();
    nextPoll = Date.now() + (locked() || solveActive(state.data) ? 1500 : 5000);
  } catch (error) {
    if (noticeSource !== "connection") message("Can’t reach the workbench. Check that its PowerShell window is still open. Trying again…", "connection");
    nextPoll = Date.now() + 2500;
  } finally { syncing=false; }
}
function openRunDialog() {
  const changed = hasDraft();
  $("run-changes").hidden = !changed;
  $("run-changes").innerHTML = changed ? "<strong>Starts from " + escapeHtml(state.run) + " with these changes to " + escapeHtml(shortId(state.concept)) + "</strong>" + list(draftChanges()) : "";
  $("project-field").hidden = changed;
  $("run-error").hidden = true;
  $("run-dialog").showModal();
}
async function solve() {
  if (busy||pending||previewError||locked()) return;
  busy=true;
  controls();
  try {
    const body={gated:$("run-form").elements.mode.value==="gated"};
    if (!hasDraft() && $("project-select").value) body.project=$("project-select").value;
    if (hasDraft()) Object.assign(body,{parent:state.run,concept:state.concept,parameters:state.draft});
    const job=await api("/api/runs",body);
    $("run-dialog").close();
    state.runs.unshift(job);
    state.drawer=false;
    state.stage="M4";
    state.display="cad";
    await selectRun(job.id);
  } catch (error) {
    if ($("run-dialog").open) { $("run-error").textContent = error.message; $("run-error").hidden = false; }
    else message(error.message);
  }
  finally { busy=false; controls(); }
}
function setChat(open) {
  $("chat").hidden=!open;
  $("chat-toggle").setAttribute("aria-expanded",open);
  $(open ? "chat-input" : "chat-toggle").focus();
}
function setDrawer(stage) {
  if (!state.drawer || state.stage !== stage) newEntry();
  state.stage=stage;
  state.drawer=true;
  renderDrawer();
  saveAddress();
  $("stage-title").focus();
}
function closeDrawer() {
  newEntry();
  state.drawer=false;
  render();
  $("main").focus();
}
// Changed dimensions exist only on this page, so ask before leaving them.
const keepDraft = () => hasDraft() && !confirm("Leave this shape and lose the changed dimensions?\n\n" + draftChanges().join("\n"));
function showFeature(tag, focus=false) {
  feature=tag;
  $("feature-caption").textContent=tag.replaceAll("_"," ");
  $("feature-caption").hidden = !tag;
  if (focus && state.display !== "cad") { state.display = "cad"; renderCanvas(); }
  if (focus) viewer?.selectRegion(tag,true);
  pressed("feature",tag);
}
function addChat(role,content) {
  const line=document.createElement("div");
  line.className="wb-msg wb-msg-"+(role==="user"?"user":"bot");
  line.textContent=content;
  $("chat-log").append(line);
  $("chat-log").scrollTop=$("chat-log").scrollHeight;
  return line;
}
let chatting=false;
const chatHistory=[];
async function sendChat() {
  const input=$("chat-input"), prompt=input.value.trim();
  if (!prompt||chatting) return;
  chatting=true;
  const submit=$("chat-form").querySelector("button");
  submit.disabled=true;
  const source={run:state.run,concept:state.concept,parameters:{...state.draft}};
  const before=version;
  $("chat-start").hidden = true;
  addChat("user",prompt);
  chatHistory.push({role:"user",content:prompt});
  input.value="";
  const line=addChat("assistant","Thinking…");
  $("chat-trace").hidden = false;
  $("chat-trace").textContent=source.concept?"Reading "+source.concept+" and run evidence":"Reading project requirements";
  try {
    const result=await api("/api/chat",{...source,messages:chatHistory.slice(-7)});
    line.textContent=result.reply;
    $("chat-provider").textContent=result.mode==="llm"?result.model:"No AI model running";
    chatHistory.push({role:"assistant",content:result.reply.slice(0,2000)});
    let trace=result.mode==="llm"?"Model answered · "+result.provider:"No AI model is running, so this answer comes from fixed rules.";
    const updates=Object.entries(result.updates);
    if (updates.length) {
      if (state.run===source.run&&state.concept===source.concept&&version===before) {
        setDraft(result.updates);
        trace="Draft · "+updates.map(([key,value])=>labelOf(key)+" "+value+" mm").join(" / ");
      } else {
        trace="Draft discarded · active run, concept, or dimensions changed";
      }
    }
    $("chat-trace").textContent=trace;
  } catch (error) { line.textContent=error.message; $("chat-trace").textContent="Chat request failed"; }
  finally { chatting=false; submit.disabled=false; $("chat-log").scrollTop=$("chat-log").scrollHeight; }
}
function chooseConcept(cid) {
  const wasOpen = state.drawer;
  if (cid!==state.concept) {
    if (keepDraft()) { $("concept-select").value = state.concept; return; }
    clearDraft();
    state.concept=cid;
  }
  if (wasOpen) newEntry();
  state.drawer=false;
  state.display="cad";
  render();
  if (wasOpen) $("concept-select")?.focus();
}
document.addEventListener("click",event=>{
  const button=event.target.closest("button");
  if (!button) return;
  if (button.dataset.locatorDraft) {
    saveWorkingLoadArtifact("/locator-draft", {concept: button.dataset.locatorDraft}, button,
      "Provisional locator STEP generated. The saved geometry is unchanged.");
    return;
  }
  if (button.hasAttribute("data-use-dfmea-suggestion")) {
    const form = button.closest("form");
    const suggestion = state.data.dfmea_suggestions?.[form.dataset.item];
    if (!suggestion) return;
    for (const rating of ["severity", "occurrence", "detection"]) form.elements[rating].value = suggestion[rating];
    form.elements.review_status.value = "DRAFT";
    form.elements.action_priority.value = "";
    form.elements.priority_reference.value = "";
    rememberDfmeaDraft(form);
    done("Starting estimates copied back. Check each value before you save.");
    form.elements.severity.focus();
    return;
  }
  if (button.dataset.dfmeaMode || button.hasAttribute("data-dfmea-close")) {
    const shown = selectedDfmeaMode;
    selectedDfmeaMode = button.dataset.dfmeaMode === shown ? "" : button.dataset.dfmeaMode || "";
    renderDrawer();
    if (selectedDfmeaMode) $("dfmea-review-title")?.focus();
    else $("stage-content").querySelector('[data-dfmea-mode="' + shown + '"]')?.focus();
    return;
  }
  if (button.dataset.prompt) { $("chat-input").value = button.dataset.prompt; sendChat(); return; }
  if (button.hasAttribute("data-close-dialog")) { button.closest("dialog").close(); return; }
  const linkedRequirement = button.dataset.dfmeaReq || button.dataset.batchReq;
  if (linkedRequirement) {
    selectedEvidenceRequirement = rtmQuery = linkedRequirement;
    rtmStatus = "";
      setDrawer("M7");
    $("rtm-evidence-title")?.focus();
    return;
  }
  if (button.dataset.solveAction) {
    changeSolveQueue({action: button.dataset.solveAction}, button);
    return;
  }
  if (button.hasAttribute("data-m8-preflight")) {
    button.disabled = true;
    const run = state.run;
    const runBase = base();
    api(runBase + "/preflight", {}).then(report => {
      if (state.run === run) {
        state.data.preflight = report;
        renderDrawer();
        if (state.drawer && state.stage === "M8") $("stage-content").querySelector("[data-m8-preflight]")?.focus();
        done("Solver files checked. " + report.passed + " passed, " + report.failed + " failed");
      }
    }).catch(error => message(error.message)).finally(() => {button.disabled = false;});
    return;
  }
  if (button.dataset.rtmEvidence) {
    selectedEvidenceRequirement = button.dataset.rtmEvidence;
    const result = $("rtm-evidence");
    result.innerHTML = requirementEvidence(state.data, selectedEvidenceRequirement);
    result.hidden = false;
    $("stage-content").querySelectorAll("[data-rtm-evidence]").forEach(control =>
      control.setAttribute("aria-pressed", control === button));
    $("rtm-evidence-title").focus();
    return;
  }
  const {stage,concept,display,view,run,feature:tag}=button.dataset;
  if (stage === "overview") { if (state.drawer) closeDrawer(); }
  else if (stage) setDrawer(stage);
  if (concept) chooseConcept(concept);
  if (display) { state.display=display; renderCanvas(); }
  if (view) {
    state.display="cad";
    state.camera=view;
    renderCanvas();
    viewer?.setView(view);
    pressed("view",view);
    $("camera-menu").open = false;
    $("camera-menu").querySelector("summary").focus();
  }
  if (tag) showFeature(tag,true);
  if (run) selectRun(run).catch(error=>message(error.message));
  if (button.hasAttribute("data-stop-run")) {
    if (!confirm("End this run here? The later stages will not run, and it cannot be resumed.")) return;
    button.disabled=true;
    api(base()+"/stop",{}).then(() => {
      if (state.data?.status === "stopped") done("Run ended at the review.");
      else message("Ending this run at the current review.", "stop", "info");
    })
      .catch(error=>{button.disabled=false;message(error.message);});
  }
});
$("core-panel").addEventListener("input",event=>{
  const key=event.target.dataset.dimension;
  if (key&&event.target.type==="range") setDraft({[key]:event.target.valueAsNumber});
});
$("core-panel").addEventListener("change",event=>{
  if (event.target.id==="concept-select") chooseConcept(event.target.value);
  const key=event.target.dataset.dimension;
  if (key&&event.target.type==="number") {
    if (event.target.validity.valid && Number.isFinite(event.target.valueAsNumber)) {
      setDraft({[key]:event.target.valueAsNumber});
    } else {
      event.target.value=state.draft[key]??currentConcept()?.artifact.parameters[key];
      const {min,max,unit} = view().dimensions[key];
      message(labelOf(key) + " must be between " + min + " and " + max + " " + unit + ".");
    }
  }
});
$("draft-bar").addEventListener("click",event=>{
  if (event.target.id==="reset-draft"&&hasDraft()) {
    const saved=currentConcept()?.artifact.parameters;
    setDraft(Object.fromEntries(Object.keys(state.draft).map(key=>[key,saved[key]])));
  }
});
$("cad-canvas").addEventListener("orbit",()=>{state.camera="iso";pressed("view","");});
$("cad-canvas").addEventListener("interface",event=>showFeature(event.detail));
$("wireframe").addEventListener("click",event=>{
  const on=event.currentTarget.getAttribute("aria-pressed")!=="true";
  event.currentTarget.setAttribute("aria-pressed",on);
  viewer?.wireframe(on);
});
$("fit").addEventListener("click",()=>{
  state.display="cad";
  renderCanvas();
  viewer?.setView(state.camera);
  pressed("view",state.camera);
});
$("register").addEventListener("click",()=>{
  if (blueprint) { viewer.clearBlueprint(); blueprint = ""; }
  else if (viewer?.register()) {
    blueprint=String(Date.now());
    done("Outline kept. Change a dimension to see what moves.");
  }
  controls();
});
$("chat-toggle").addEventListener("click",()=>setChat($("chat").hidden));
$("chat-close").addEventListener("click",()=>setChat(false));
$("run-select").addEventListener("change",event=>{
  if (keepDraft()) { event.currentTarget.value = state.run; return; }
  newEntry();
  selectRun(event.currentTarget.value).catch(error=>message(error.message));
});
$("run-new").addEventListener("click",openRunDialog);
$("run-form").addEventListener("submit",event=>{event.preventDefault();solve();});
$("notice-close").addEventListener("click",()=>message());
$("help-open").addEventListener("click",()=>$("help-dialog").showModal());
$("help-stages").innerHTML = Object.entries(STAGES).filter(([id]) => id !== "audit").map(([id, [title,, text]]) =>
  "<div><dt>" + id + " " + escapeHtml(title) + "</dt><dd>" + escapeHtml(text) + "</dd></div>").join("");
window.addEventListener("popstate",()=>{
  const asked = new URLSearchParams(location.search), stage = asked.get("stage"), run = asked.get("run");
  if (run && run !== state.run && keepDraft()) { newEntry(); saveAddress(); return; }
  state.drawer = Boolean(STAGES[stage]);
  if (state.drawer) state.stage = stage;
  if (run && run !== state.run) selectRun(run).catch(error=>message(error.message));
  else render();
});
window.addEventListener("beforeunload",event=>{ if (hasDraft() || dfmeaDrafts.size) event.preventDefault(); });
$("chat-form").addEventListener("submit",event=>{event.preventDefault();sendChat();});
$("chat-input").addEventListener("keydown",event=>{
  if (event.key==="Enter"&&!event.shiftKey&&!event.isComposing) {event.preventDefault();sendChat();}
});
document.addEventListener("keydown",event=>{
  if (event.key!=="Escape" || document.querySelector("dialog[open]")) return;
  if (!$("chat").hidden) setChat(false);
  else if ($("camera-menu").open) {
    $("camera-menu").open=false;
    $("camera-menu").querySelector("summary").focus();
  }
});
document.addEventListener("input", event => {
  const form = event.target.closest("#dfmea-review-form");
  if (form) {
    rememberDfmeaDraft(form);
    return;
  }
  if (event.target.id !== "rtm-search") return;
  rtmQuery = event.target.value;
  filterRtm();
});
async function changeSolveQueue(body, button) {
  if (busy) return;
  const run = state.run;
  busy = button.disabled = true;
  try {
    await api(base() + "/solve-queue", body);
    if (state.run === run) {
      await selectRun(run, false);
      renderDrawer();
      if (state.stage === "M8") {
        const display = $("solve-queue-display");
        display?.querySelector("[data-solve-action]")?.focus();
        if (!display?.contains(document.activeElement)) $("stage-title")?.focus();
      }
      nextPoll = 0;
      done(body.action === "cancel" ? "Cancellation requested." :
        body.action === "resume" ? "Resumed the unfinished cases." : "CalculiX queue started.");
    }
  } catch (error) {
    message(error.message);
  } finally {
    busy = button.disabled = false;
    controls();
  }
}

async function saveWorkingLoadArtifact(route, body, button, notice) {
  if (busy) return;
  const run = state.run;
  busy = button.disabled = true;
  try {
    await api(base() + route, body);
    if (state.run === run) {
      await selectRun(run, false);
      renderDrawer();
      $("stage-title")?.focus();
      done(notice);
    }
  } catch (error) {
    message(error.message);
  } finally {
    busy = button.disabled = false;
    controls();
  }
}

document.addEventListener("submit", event => {
  const form = event.target;
  if (form.id !== "working-load-assembly-form") return;
  event.preventDefault();
  const body = Object.fromEntries(new FormData(form));
  body.confirmed = Boolean(body.confirmed);
  saveWorkingLoadArtifact("/working-load-assembly", body, form.querySelector('button[type="submit"]'),
    "Assembly review saved. Select the working-load case in Run CalculiX.");
});

document.addEventListener("submit", async event => {
  const form = event.target;
  if (form.id !== "dfmea-review-form") return;
  event.preventDefault();
  if (busy) return;
  const fields = new FormData(form);
  const body = {...Object.fromEntries(fields), item_id: form.dataset.item,
    revision: Number(form.dataset.revision), evidence_ids: fields.getAll("evidence_ids")};
  for (const key of ["severity", "occurrence", "detection"]) body[key] = body[key] ? Number(body[key]) : null;
  for (const key of ["action_priority", "due_date"]) body[key] = body[key] || null;
  const run = state.run;
  const draftKey = dfmeaDraftKey(body.item_id);
  const button = form.querySelector('button[type="submit"]');
  busy = button.disabled = true;
  try {
    await api(base() + "/dfmea-review", body);
    dfmeaDrafts.delete(draftKey);
    if (state.run === run) {
      await selectRun(run, false);
      renderDrawer();
      if (state.stage === "M6") $("dfmea-review-title")?.focus();
      done("Saved " + body.item_id + " review.");
    }
  } catch (error) { message(error.message); }
  finally { busy = button.disabled = false; controls(); }
});
document.addEventListener("change", event => {
  if (event.target.id === "rtm-status") {
    rtmStatus = event.target.value;
      filterRtm();
    return;
  }
  const form = event.target.closest("#evidence-form");
  if (!form) return;
  const activity = verificationActivities(state.data.dvp).find(item => item.dvp_id === form.elements.activity_id.value);
  if (event.target.name === "activity_id") {
    form.elements.requirement_id.replaceChildren(new Option("Choose a requirement", ""),
      ...(activity?.req_ids || []).map(id => new Option(id, id)));
    $("evidence-criterion").textContent = activity ? verificationCriterion(activity) : "";
    form.elements.closes_requirement.checked = false;
  }
  const entry = state.data.evidence?.requirements[form.elements.requirement_id.value];
  if (["activity_id", "requirement_id"].includes(event.target.name)) {
    const criteria = (entry?.criteria || []).filter(item => item.activity_id === form.elements.activity_id.value);
    form.elements.criterion_id.replaceChildren(new Option("Whole activity report", ""),
      ...criteria.map(item => new Option(item.text, item.id)));
  }
  const criterionSelected = Boolean(form.elements.criterion_id.value);
  const outcome = form.elements.outcome;
  const requiresWorkingLoadEvidence = view().working_load_requirements.includes(form.elements.requirement_id.value);
  const screeningOnly = screeningActivity(activity);
  const passed = outcome.querySelector('option[value="PASSED"]');
  const notApplicable = outcome.querySelector('option[value="NOT_APPLICABLE"]');
  passed.disabled = screeningOnly;
  notApplicable.disabled = !criterionSelected || requiresWorkingLoadEvidence || screeningOnly;
  if (outcome.selectedOptions[0]?.disabled) outcome.value = "EVALUATED";
  const closure = form.elements.closes_requirement;
  closure.disabled = !entry?.can_sign_off || outcome.value !== "PASSED" || criterionSelected;
  if (closure.disabled || ["activity_id", "requirement_id", "criterion_id"].includes(event.target.name)) closure.checked = false;
  $("evidence-sign-off-status").textContent = screeningOnly ?
    "Screening evidence is available for comparison. Use the linked verification activity to sign off." :
    !entry ? "" : entry.can_sign_off ?
    "To sign off, choose Whole activity report and Passed." :
    requiresWorkingLoadEvidence ? "Sign-off needs passing analysis from a current reviewed working-load assembly and a passing physical rig report." :
    "Sign-off requires passing evidence or a documented not-applicable disposition for every linked criterion and resolution of failed reports.";
});
document.addEventListener("submit", async event => {
  const form = event.target;
  if (!["evidence-form", "evidence-solve-form"].includes(form.id)) return;
  event.preventDefault();
  if (busy) return;
  const fields = Object.fromEntries(new FormData(form));
  const button = form.querySelector("button[type=submit]");
  if (form.id === "evidence-solve-form") {
    const body = {action: "start", allow_exploratory: Boolean(fields.allow_exploratory)};
    if (fields.activity_id) body.activity_ids = [fields.activity_id];
    await changeSolveQueue(body, button);
    return;
  }
  const body = {...fields, criterion_id: fields.criterion_id || null, closes_requirement: Boolean(fields.closes_requirement)};
  const run = state.run;
  busy = true;
  button.disabled = true;
  try {
    const record = await api(base() + "/evidence", body);
    if (state.run === run) {
      selectedEvidenceRequirement = record.requirement_ids[0];
      await selectRun(run, false);
      renderDrawer();
      if (state.stage === "M7") $("rtm-evidence-title")?.focus();
      done(record.closes_requirement ? "Requirement sign-off saved." :
        "Evidence saved · " + record.outcome.toLowerCase().replaceAll("_", " "));
    }
  } catch (error) {
    message(error.message);
  } finally {
    busy = false;
    button.disabled = false;
    controls();
  }
});
document.addEventListener("submit",async event=>{
  if (event.target.id!=="review-form") return;
  event.preventDefault();
  const data=Object.fromEntries(new FormData(event.target));
  const url=base();
  try {
    const reviews=await api(url+"/review",{...data,stage:state.stage});
    if (url===base()) {state.data.reviews=reviews;renderDrawer();done("Engineer review recorded.");}
  } catch (error) {message(error.message);}
});
api("/api/project").then(project=>{
  $("chat-provider").textContent="Set to use " + project.assistant.model;
  $("project-select").replaceChildren(...project.projects.map(item=>new Option(item.name,item.id,false,item.id===project.default)));
  for (const [folder,reason] of Object.entries(project.project_problems)) {
    const option=new Option(folder+" (cannot load)",""); option.disabled=true; option.title=reason;
    $("project-select").append(option);
  }
  const [problem]=Object.values(project.project_problems); if (problem) message(problem);
}).catch(error=>message(error.message));
sync();
setInterval(sync,1800);
