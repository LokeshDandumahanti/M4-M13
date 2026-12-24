import {createVerificationPanel} from "./verify.js";

// Compatibility entry point for saved /verify links. The same controller is
// mounted inside the main workbench's M9–M13 stage drawer.
const select = document.getElementById("run-select");
const container = document.getElementById("verify");
const message = text => {
  const node = document.getElementById("message");
  node.textContent = text; node.hidden = !text;
};
const panel = createVerificationPanel({onError: message});
function choose(run) {
  history.replaceState(null, "", "/verify?run=" + encodeURIComponent(run));
  document.getElementById("workbench-link").href = "/?run=" + encodeURIComponent(run) + "&stage=M9";
  panel.setContext({run, stage: "all", container});
}
select.addEventListener("change", event => choose(event.target.value));
fetch("/api/runs").then(async response => {
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Could not load saved runs.");
  const complete = result.filter(item => item.status === "complete");
  const requested = new URLSearchParams(location.search).get("run");
  if (!complete.length) { message("No complete run. Run M4 to M8 in the workbench first."); return; }
  select.replaceChildren(...complete.map(item => new Option(item.id, item.id)));
  select.value = complete.some(item => item.id === requested) ? requested : complete[0].id;
  choose(select.value);
}).catch(error => message(error.message));
window.addEventListener("pagehide", () => panel.destroy(), {once: true});
