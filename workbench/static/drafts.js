const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? "-").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);
const badge = (text, kind = "") => '<span class="pill ' + kind + '">' + escapeHtml(text) + "</span>";
const LABELS = {"Needs fixing": "bad", Assumption: "warn", Sourced: "good"};
const STATES = {open: ["Not decided", ""], approved: ["Approved", "good"], rejected: ["Rejected", ""], lapsed: ["Approval lapsed", "bad"]};
const KINDS = {requirement: "Requirement", library: "Failure library", part: "Part data", test: "Planned test",
  public_record: "Public record", engineer: "Engineer", none: "No source"};
const COVERAGE = {existing: "Already had a failure mode", drafted: "Drafted here", no_failure_mode: "No failure mode needed",
  absent: "Missing from the pipeline", open: "Still open"};
let view = null, editing = "";

async function api(route, body) {
  const options = body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {};
  const response = await fetch(route, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}
function message(text) { $("message").textContent = text; $("message").hidden = !text; }
const title = name => name.replaceAll("_", " ").replace(/^./, char => char.toUpperCase());
const lineText = line => line.failure_mode?.text || line.name || "Planned test " + line.existing_test_id;

function sourceText(claim) {
  const at = claim.quote ? claim.source_text.indexOf(claim.quote) : -1;
  if (at < 0) return escapeHtml(claim.source_text);
  return escapeHtml(claim.source_text.slice(0, at)) + "<mark>" + escapeHtml(claim.quote) + "</mark>" +
    escapeHtml(claim.source_text.slice(at + claim.quote.length));
}
function claimRow(name, claim, findings) {
  const source = claim.source_kind === "none" ? "<em>None</em>" :
    "<strong>" + escapeHtml(KINDS[claim.source_kind] + " " + claim.source_id) + "</strong>" +
    (claim.source_text ? "<br>" + sourceText(claim) : "");
  const notes = findings.filter(item => item.where === name)
    .map(item => '<p class="draft-' + item.level + '">' + escapeHtml(item.message) + "</p>").join("");
  return "<tr><th scope=\"row\">" + escapeHtml(title(name)) + "</th><td>" + escapeHtml(claim.text) + notes + "</td><td>" + source + "</td></tr>";
}
function editForm(item) {
  return '<form class="inspector-form" data-edit><p>Change only what is wrong. A statement marked as your own needs no quote and carries your name.</p>' +
    Object.entries(item.claims).map(([name, claim]) => '<fieldset data-claim="' + name + '"><legend>' + escapeHtml(title(name)) + "</legend>" +
      '<label>Statement<textarea data-field="text" rows="2" maxlength="400">' + escapeHtml(claim.text) + "</textarea></label>" +
      '<label>Source<select data-field="source"><option value="keep">' + escapeHtml(KINDS[claim.source_kind] + " " + claim.source_id) +
      '</option><option value="engineer">My own statement</option>' +
      (claim.source_kind === "none" ? "" : '<option value="none">No source, an assumption</option>') + "</select></label>" +
      '<label>Quote<textarea data-field="quote" rows="2" maxlength="600">' + escapeHtml(claim.quote) + "</textarea></label></fieldset>").join("") +
    '<div class="export-grid"><button type="submit">Save edit</button><button type="button" data-cancel>Cancel</button></div></form>';
}
function lineCard(item) {
  const {line, claims, findings} = item, id = line.line_id, [state, kind] = STATES[item.state];
  const facts = [line.requirement_ids.join(", "), line.failure_line_id && "For " + line.failure_line_id,
    line.existing_test_id && "Planned test " + line.existing_test_id, line.test_id && "Planned test " + line.test_id,
    line.cause_kind && title(line.cause_kind) + " cause", line.library_id && "Library " + line.library_id, line.method && title(line.method)];
  const other = findings.filter(finding => !claims[finding.where]);
  const refused = item.label === "Needs fixing";
  return '<article class="card" id="' + id + '" tabindex="-1"><h2>' + escapeHtml(id + " · " + lineText(line)) + "</h2>" +
    "<p>" + badge(item.label, LABELS[item.label]) + " " + badge(state, kind) + (item.edited ? " " + badge("Edited") : "") + "</p>" +
    '<p class="muted">' + escapeHtml(facts.filter(Boolean).join(" · ")) + "</p>" +
    other.map(finding => '<p class="draft-' + finding.level + '">' + escapeHtml(title(finding.where) + ": " + finding.message) + "</p>").join("") +
    (editing === id ? editForm(item) :
      '<div class="table-wrap" tabindex="0" role="region" aria-label="' + id + ' statements"><table class="draft-claims"><thead><tr><th scope="col">Field</th>' +
      '<th scope="col">Drafted statement</th><th scope="col">Source</th></tr></thead><tbody>' +
      Object.entries(claims).map(([name, claim]) => claimRow(name, claim, findings)).join("") + "</tbody></table></div>" +
      '<div class="draft-decide"><label>Note<textarea data-note rows="1" maxlength="1000"></textarea></label>' +
      '<button data-action="approve"' + (refused ? ' disabled title="A check refused this line. Edit it first."' : "") + ">Approve</button>" +
      '<button data-action="edit">Edit</button><button data-action="reject">Reject</button></div>') +
    (item.history.length ? "<details><summary>Decisions (" + item.history.length + ")</summary><ul>" + item.history.slice().reverse().map(entry =>
      "<li>" + escapeHtml([entry.engineer, entry.action, new Date(entry.at).toLocaleString(), entry.note].filter(Boolean).join(" · ")) + "</li>").join("") + "</ul></details>" : "") +
    "</article>";
}
function render() {
  const count = state => view.lines.filter(item => item.state === state).length;
  $("counts").textContent = view.lines.length + " lines · " + count("approved") + " approved · " + (count("open") + count("lapsed")) + " to decide";
  const states = Object.entries(COVERAGE).map(([key, label]) => [label, Object.entries(view.coverage).filter(([, item]) => item.state === key)]);
  const problems = Object.entries(view.drafts).flatMap(([role, draft]) => [
    draft.status === "COMPLETE" ? "" : title(role) + " is incomplete. " + draft.problem,
    ...draft.findings.map(item => item.where + ": " + item.message)]).filter(Boolean);
  const section = (role, heading) => {
    const lines = view.lines.filter(item => item.role === role);
    return lines.length ? "<h2>" + heading + "</h2>" + lines.map(lineCard).join("") : "";
  };
  $("draft").innerHTML = '<article class="card"><h2>' + escapeHtml(view.project_name) + "</h2><p>" +
    escapeHtml("Drafted by " + view.drafts.dfmea.model + " for " + view.part.concept_id + " from run " + view.part.run) +
    ". Nothing here is rated or approved until you decide.</p>" +
    (problems.length ? '<ul class="draft-error">' + problems.map(item => "<li>" + escapeHtml(item) + "</li>").join("") + "</ul>" : "") +
    "<details><summary>Requirements: " + states.filter(([, items]) => items.length).map(([label, items]) => items.length + " " + label.toLowerCase()).join(", ") +
    "</summary>" + states.filter(([, items]) => items.length).map(([label, items]) => "<p><strong>" + label + "</strong></p><ul>" + items.map(([id, item]) =>
      "<li>" + escapeHtml(id + " · " + (item.failure_modes?.join(", ") || item.note)) + "</li>").join("") + "</ul>").join("") + "</details></article>" +
    section("dfmea", "Failure modes") + section("test_plan", "Tests") +
    '<article class="card" id="use"><h2>Use the approved lines</h2><p>This saves the approved lines to the project folder. No run uses them until you ask for it.</p>' +
    '<button data-save>Save approved lines</button><pre id="saved" hidden></pre></article>';
}
async function load(name) {
  editing = "";
  view = await api("/api/drafts/" + encodeURIComponent(name));
  render();
}
async function decide(id, body) {
  const engineer = $("engineer").value.trim();
  if (!engineer) { $("engineer").focus(); throw new Error("Enter your name first."); }
  const revision = view.lines.find(item => item.line.line_id === id).history.length;
  view = await api("/api/drafts/" + encodeURIComponent(view.name) + "/decision", {line_id: id, revision, engineer, ...body});
  editing = "";
  render();
  $(id).focus({preventScroll: true});
  message("");
}
function changes(form, item) {
  const changed = {};
  for (const box of form.querySelectorAll("[data-claim]")) {
    const name = box.dataset.claim, {text, source_kind, source_id, quote} = item.claims[name];
    const field = key => box.querySelector('[data-field="' + key + '"]').value;
    const source = field("source"), next = {text: field("text"), source_kind, source_id, quote: field("quote")};
    if (source !== "keep") Object.assign(next, {source_kind: source, source_id: "", quote: ""});
    if (next.text !== text || next.quote !== quote || source !== "keep") changed[name] = next;
  }
  return changed;
}
$("draft").addEventListener("click", event => {
  const button = event.target.closest("button"), id = button?.closest("article")?.id;
  if (!id) return;
  if (button.hasAttribute("data-save")) {
    api("/api/drafts/" + encodeURIComponent(view.name) + "/save-approved", {}).then(saved => {
      message("");
      $("saved").hidden = false;
      $("saved").textContent = saved.lines + " lines saved to " + saved.file + "\n\nuv run --no-sync python -m scripts.run_project " +
        saved.project + " --all-concepts --with-approved " + saved.file + " --out runs/<name>";
    }).catch(error => message(error.message));
    return;
  }
  if (button.hasAttribute("data-cancel")) { editing = ""; render(); return; }
  const action = button.dataset.action;
  if (action === "edit") { editing = id; render(); $(id).querySelector("textarea").focus(); return; }
  if (action) decide(id, {action, note: button.closest("article").querySelector("[data-note]").value}).catch(error => message(error.message));
});
$("draft").addEventListener("submit", event => {
  event.preventDefault();
  const id = event.target.closest("article").id;
  decide(id, {action: "edit", changes: changes(event.target, view.lines.find(item => item.line.line_id === id))}).catch(error => message(error.message));
});
$("draft-select").addEventListener("change", event => load(event.target.value).catch(error => message(error.message)));
api("/api/drafts").then(drafts => {
  $("draft-select").replaceChildren(...drafts.map(item => new Option(item.name, item.name)));
  $("draft-select").hidden = !drafts.length;
  if (drafts.length) return load(drafts[0].name);
  $("counts").textContent = "No drafts yet";
  $("engineer").closest("label").hidden = true;
  $("draft").innerHTML = '<article class="card"><h2>No AI drafts to review yet</h2>' +
    "<p>When a model drafts failure modes and tests, each line appears here with its source. An engineer approves, edits or rejects it. " +
    "Nothing enters a run without that approval.</p>" +
    "<p>No local AI model has passed the project's trial yet, so there is nothing to review. The failure modes and tests in the saved runs were not drafted here.</p>" +
    '<p><a class="button" href="/">Back to the workbench</a></p></article>';
}).catch(error => message(error.message));
