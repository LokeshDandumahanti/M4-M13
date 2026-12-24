const esc = value => String(value ?? "").replace(/[&<>\"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;", "'":"&#39;"})[c]);
const valid = value => Number.isFinite(Number(value));
const bar = (label, value, max, display, status = "") => `<div class="sv-row"><div class="sv-label"><span>${esc(label)}</span><strong>${esc(display)}</strong></div><div class="sv-meter" role="img" aria-label="${esc(label)}: ${esc(display)}"><span class="sv-fill ${status === "FAIL" ? "sv-fail" : ""}" style="width:${Math.max(0, Math.min(100, max > 0 ? value / max * 100 : 0))}%"></span></div></div>`;
const unavailable = label => `<p class="draft-note">${esc(label)} unavailable: report data is missing.</p>`;

export function requirementVisual(counts = {}) {
  const keys = ["FAIL", "STALE", "NOT_EVALUATED", "OPEN", "INCOMPLETE", "SCREENED_PASS", "DRAFTED", "PASS", "NO_EVIDENCE"];
  const entries = keys.filter(k => valid(counts[k]) && Number(counts[k]) > 0);
  if (!entries.length) return unavailable("Requirement counts");
  const max = Math.max(...entries.map(k => Number(counts[k])));
  return `<section class="stage-visual" aria-label="Requirement evidence counts"><h3>Evidence count</h3>${entries.map(k => bar(k.replaceAll("_", " "), Number(counts[k]), max, String(counts[k]), k === "FAIL" ? "FAIL" : "")).join("")}</section>`;
}

export function feasibilityVisual(search = {}) {
  const pass = search.candidates_meeting_worst_case, fail = search.lighter_candidates_failing_forming_rules;
  if (!valid(pass) || !valid(fail)) return unavailable("Robust candidate counts");
  const max = Math.max(1, Number(pass), Number(fail));
  return `<section class="stage-visual" aria-label="M10 robust candidate counts"><h3>Robust feasibility</h3>${bar("Met all worst case gates", Number(pass), max, String(pass))}${bar("Lighter candidates failed forming", Number(fail), max, String(fail), Number(fail) ? "FAIL" : "")}</section>`;
}

export function blankVisual(blank = {}) {
  const rows = Object.entries(blank).filter(([, size]) => Array.isArray(size) && size.length >= 2 && size.slice(0,2).every(valid));
  if (!rows.length) return unavailable("Blank envelope");
  return `<section class="stage-visual"><h3>Blank envelope · schematic</h3><p>Rectangular envelope only; not a flat cut drawing.</p>${rows.map(([k, size]) => `<div class="sv-blank" role="img" aria-label="K-factor ${esc(k)} blank envelope ${esc(size[0])} by ${esc(size[1])} millimetres"><span>${esc(k)}</span><strong>${esc(size[0])} × ${esc(size[1])} mm</strong></div>`).join("")}</section>`;
}

export function springbackVisual(rows = []) {
  const validRows = rows.filter(s => valid(s.target_deg) && valid(s.tool_deg));
  if (!validRows.length) return unavailable("Springback angles");
  const max = Math.max(1, ...validRows.flatMap(s => [Math.abs(Number(s.target_deg)), Math.abs(Number(s.tool_deg))]));
  return `<section class="stage-visual"><h3>Bend angle · target vs tool</h3>${validRows.map(s => `<div class="sv-compare"><strong>${esc(s.bend)}</strong>${bar("Target", Math.abs(Number(s.target_deg)), max, `${esc(s.target_deg)}°`)}${bar("Tool", Math.abs(Number(s.tool_deg)), max, `${esc(s.tool_deg)}°`)}</div>`).join("")}</section>`;
}

export function toolClearanceVisual(rows = []) {
  const validRows = rows.filter(a => valid(a.tool_diameter_mm) && valid(a.largest_clear_diameter_mm));
  if (!validRows.length) return unavailable("Tool clearance");
  const max = Math.max(1, ...validRows.flatMap(a => [Number(a.tool_diameter_mm), Number(a.largest_clear_diameter_mm)]));
  return `<section class="stage-visual"><h3>Tool diameter vs clear opening</h3>${validRows.map(a => `<div class="sv-compare"><strong>${esc(a.hole)}</strong>${bar("Tool", Number(a.tool_diameter_mm), max, `Ø${esc(a.tool_diameter_mm)} mm`, a.status)}${bar("Clear", Number(a.largest_clear_diameter_mm), max, `Ø${esc(a.largest_clear_diameter_mm)} mm`)}</div>`).join("")}</section>`;
}

export function toleranceVisual(rows = [], coplanarity = null) {
  const validRows = rows.filter(p => valid(p.share_within_tolerance));
  const parts = validRows.map(p => bar(p.feature, Number(p.share_within_tolerance) * 100, 100, `${(Number(p.share_within_tolerance) * 100).toFixed(2)}% within Ø${esc(p.position_tolerance_dia_mm)} mm`, p.status));
  if (coplanarity && valid(coplanarity.share_within)) parts.push(bar(`Coplanarity · ${coplanarity.feet} feet`, Number(coplanarity.share_within) * 100, 100, `${(Number(coplanarity.share_within) * 100).toFixed(2)}% within ${esc(coplanarity.limit_mm)} mm`, coplanarity.status));
  return parts.length ? `<section class="stage-visual"><h3>Probability within tolerance</h3>${parts.join("")}</section>` : unavailable("Tolerance probability");
}
