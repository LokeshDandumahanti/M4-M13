const $ = id => document.getElementById(id);
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);
const TONES = {BACKED: "good", PARTLY: "info", NONE: "warn", DIFFERS: "bad", NO_RECORD: "bad"};
const READ = {full: "read", part: "read in part", extract: "seen in search results only"};
let report = null, wanted = "";

async function api(route) {
  const response = await fetch(route), data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}
function message(text) { $("message").textContent = text; $("message").hidden = !text; }
const badge = level => '<span class="pill ' + TONES[level] + '">' + escapeHtml(report.levels[level]) + "</span>";
const table = (label, headings, rows) => '<div class="table-wrap" tabindex="0" role="region" aria-label="' + escapeHtml(label) + '"><table class="basis-table"><thead><tr>' +
  headings.map(item => '<th scope="col">' + item + "</th>").join("") + "</tr></thead><tbody>" + rows.join("") + "</tbody></table></div>";

function sourceText(source) {
  const title = /^https?:\/\//.test(source.link || "") ?
    '<a href="' + escapeHtml(source.link) + '" target="_blank" rel="noreferrer">' + escapeHtml(source.title) + "</a>" : escapeHtml(source.title);
  return "<li>" + title + ' <span class="draft-note">(' + escapeHtml(source.kind.replaceAll("_", " ") + ", " + READ[source.read]) + ")</span></li>";
}
function itemRow(item) {
  const missing = [item.not_from_document, item.differs, item.gap, item.assumed.length &&
    "The requirements document calls this assumed (" + item.assumed.map(entry => entry.id).join(", ") + ")."].filter(Boolean);
  return '<tr><th scope="row">' + escapeHtml(item.name) + (item.value ? '<br><span class="draft-note">' + escapeHtml(item.value) + "</span>" : "") +
    (item.not_from_document ? '<br><span class="pill warn">Not from the RFQ</span>' : "") + "</th><td>" + badge(item.level) + "</td><td>" + escapeHtml(item.says) +
    (item.sources.length ? "<ul>" + item.sources.map(sourceText).join("") + "</ul>" : "") + "</td><td>" + missing.map(escapeHtml).join("<br>") + "</td></tr>";
}
function render() {
  const levels = Object.keys(report.levels), order = item => levels.indexOf(item.level);
  const modules = Object.entries(report.modules).filter(([module]) => !wanted || report.items.some(item => item.module === module && item.level === wanted));
  const choice = (level, label, count) => '<button data-level="' + level + '" aria-pressed="' + (wanted === level) + '">' + escapeHtml(label) + " (" + count + ")</button>";
  $("basis").innerHTML = '<article class="card"><h2>Where the inputs for ' + escapeHtml(report.project_name) + " come from</h2>" +
    "<p>Every limit, load, rule and starting value, and how well a source supports it. This page is not an approval, and it changes no result.</p>" +
    "<p><strong>" + escapeHtml(report.levels.BACKED) + "</strong> means that a standard, a regulation, steel-maker data, a measured study, a field record or a handbook was opened, covers this very item, and the value is not an assumption.</p>" +
    (report.items.some(item => item.not_from_document) ? "<p><strong>Not from the RFQ</strong> marks a value that the received requirements document does not give.</p>" : "") +
    '<div class="basis-filters" role="group" aria-label="Show items">' + choice("", "All", report.items.length) + levels.map(level =>
      [level, report.items.filter(item => item.level === level).length]).filter(([, count]) => count).map(([level, count]) => choice(level, report.levels[level], count)).join("") + "</div>" +
    '<nav class="basis-jump" aria-label="Stages">' + modules.map(([module, name]) => '<a href="#' + module + '">' + escapeHtml(module + " " + name) + "</a>").join("") + "</nav></article>" +
    modules.map(([module, name]) => {
      const items = report.items.filter(item => item.module === module && (!wanted || item.level === wanted)).sort((a, b) => order(a) - order(b));
      const findings = report.checks?.[module]?.findings || [];
      return '<article class="card" id="' + module + '"><h2>' + escapeHtml(module + " · " + name) + "</h2>" +
        (findings.length ? "<p><strong>" + escapeHtml(report.check_titles[module]) + "</strong></p><ul>" + findings.map(text => "<li>" + escapeHtml(text) + "</li>").join("") + "</ul>" : "") +
        (items.length ? table(module + " items", ["Item", "Level", "What the sources say", "What is missing"], items.map(itemRow)) : "<p>No items at this level.</p>") + "</article>";
    }).join("");
}
async function load(route) {
  report = await api("/api/basis/" + route);
  // The way back leads to the run this page came from.
  if (route.startsWith("run/")) $("workbench-link").href = "/?run=" + route.slice(4);
  render();
  message("");
}
$("basis-select").addEventListener("change", event => load(event.target.value).catch(error => message(error.message)));
$("basis").addEventListener("click", event => {
  const button = event.target.closest("[data-level]");
  if (!button) return;
  wanted = button.dataset.level;
  render();
  $("basis").querySelector('[data-level="' + wanted + '"]').focus();
});
api("/api/basis").then(choices => {
  const run = new URLSearchParams(location.search).get("run"), asked = run && "run/" + run;
  if (asked && !choices.some(item => item.route === asked)) choices.push({route: asked, label: "Run " + run});
  $("basis-select").replaceChildren(...choices.map(item => new Option(item.label, item.route)));
  $("basis-select").value = asked || choices[0].route;
  return load($("basis-select").value.split("/").map(encodeURIComponent).join("/"));
}).catch(error => message(error.message));
