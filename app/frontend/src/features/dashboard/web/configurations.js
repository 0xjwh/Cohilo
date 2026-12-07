import { api } from "./api.js";

const $ = id => document.getElementById(id);
const modal = $("editor");
const metricFields = { anchor: "Matching text", unit: "Unit", pattern: "Value pattern", period_pattern: "Reporting period pattern" };
const metricSourceFields = {
  ...metricFields, page_title: "Page title or heading", table_column: "Value column heading", date_column: "Date column heading",
};
const earningsFields = { company: "Company", period: "Fiscal period", event_anchor: "Calendar matching text", release_anchor: "Results matching text", date_pattern: "Date pattern" };
const labels = { ...metricSourceFields, ...earningsFields, selector: "HTML locator", role: "Source role", label: "Publisher label" };
const statusNames = { ok: "Checked", partial: "Partial check", error: "Check failed", new: "Awaiting first check" };
let editing = null;
let busy = false;
let proposalBusy = false;
let dirty = false;
let openEditorButton = null;
let needsRefinement = false;
let unmatchedRules = null;
let listRequest = 0;
let listLoaded = false;
let selectedId = new URLSearchParams(location.search).get("id");

function node(tag, css, value) {
  const element = document.createElement(tag);
  if (css) element.className = css;
  if (value !== undefined && value !== null) element.textContent = String(value);
  return element;
}
function button(name, css, action) {
  const b = node("button", css, name);
  b.type = "button";
  b.addEventListener("click", action);
  return b;
}
function clone(obj) { return JSON.parse(JSON.stringify(obj)); }
function time(value) {
  if (!value) return "Never";
  const when = new Date(value);
  return Number.isNaN(+when) ? value : when.toLocaleString();
}
function cadence(minutes) {
  if (!minutes) return "Manual refresh";
  if (minutes % 1440 === 0) return "Every " + minutes / 1440 + (minutes === 1440 ? " day" : " days");
  if (minutes % 60 === 0) return "Every " + minutes / 60 + (minutes === 60 ? " hour" : " hours");
  return "Every " + minutes + (minutes === 1 ? " minute" : " minutes");
}
function publicLink(raw) {
  try {
    const url = new URL(raw);
    if (url.username || url.password || !["http:", "https:"].includes(url.protocol)) return raw;
    const link = node("a", "", raw);
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  } catch { return raw; }
}
function message(element, value, isError = false) {
  element.textContent = value;
  element.hidden = !value;
  element.classList.toggle("issue-message", isError);
  element.classList.toggle("error", isError);
}
function detailsList(entries) {
  const dl = node("dl", "detail-list");
  for (const [label, val] of entries) {
    const dd = node("dd");
    if (val instanceof Node) dd.append(val);
    else dd.textContent = val === undefined || val === "" || val === null ? "Not set" : String(val);
    dl.append(node("dt", "", label), dd);
  }
  return dl;
}
function code(value) { return value ? node("code", "", value) : null; }
function renderCheck(check) {
  const details = node("details", "validation-detail");
  const observation = check.observation || {};
  details.append(node("summary", "", check.outcome === "pending" ? "Validation · awaiting publication" : "Source validation · " + (check.outcome || "checked")));
  const items = [
    ["Checked", time(observation.fetched_at)], ["Method", observation.method], ["Matched text", observation.excerpt],
  ];
  if (observation.value != null) items.push(["Matched value", [observation.value, observation.unit].filter(v => v != null).join(" ")]);
  if (observation.period) items.push(["Reporting period", observation.period]);
  if (observation.event_at) items.push(["Earnings date", observation.event_at]);
  if (observation.report_url) items.push(["Release", publicLink(observation.report_url)]);
  if (observation.html_tag) items.push(["HTML tag", code(observation.html_tag)]);
  if (observation.selector) items.push(["Matched HTML", code(observation.selector)]);
  for (const [label, proof] of [["Calendar", observation.event_evidence], ["Results", observation.report_evidence]]) {
    if (proof?.selector) items.push([label + " locator", code(proof.selector)]);
  }
  if (observation.url) items.push(["Retrieved URL", publicLink(observation.url)]);
  if (observation.sha256) items.push(["HTML SHA-256", code(observation.sha256)]);
  details.append(detailsList(items));
  return details;
}
function sourceTitle(list, index, kind) {
  if (kind !== "earnings") return index ? "Fallback " + index : "Primary source";
  const role = list[index].role || "both";
  const previous = list.slice(0, index).map(s => s.role || "both");
  const isFallback = previous.includes(role) || previous.includes("both");
  return (isFallback ? "Fallback" : "Primary") + " · " + ({ both: "calendar and results", calendar: "calendar", results: "results" }[role] || role);
}
function sourceView(def, index, validation) {
  const source = def.sources[index];
  const box = node("section", "source-view");
  const check = validation?.checks?.find(c => c.url === source.url && (c.role || "both") === (source.role || "both"));
  box.append(node("h4", "", sourceTitle(def.sources, index, def.kind)), detailsList([
    ["Publisher", source.label || (source.url ? new URL(source.url).hostname : null)],
    ["Source link", publicLink(source.url)],
    ["HTML tag", code(check?.observation?.html_tag) || "Not recorded"],
    ["HTML locator", code(source.selector) || code(check?.observation?.selector) || "Not set"],
    ...(source.discovered_from ? [["Discovered from", publicLink(source.discovered_from)]] : []),
  ]));
  const localFields = def.kind === "metric" ? metricSourceFields : {
    event_anchor: labels.event_anchor, release_anchor: labels.release_anchor, date_pattern: labels.date_pattern,
  };
  const rules = node("details", "rules");
  rules.append(node("summary", "", "Source rules"), detailsList(Object.entries(localFields).map(([key, label]) => [
    label, source[key] ? code(source[key]) : (def.config[key] ? "Uses monitor setting" : "Not set"),
  ])));
  box.append(rules);
  if (check) box.append(renderCheck(check));
  return box;
}
function configRow(entry, expanded) {
  const def = entry.definition;
  const count = def.sources.length;
  const row = node("details", "config-row");
  row.dataset.id = entry.id;
  row.open = expanded.has(entry.id);
  const summary = node("summary");
  const heading = node("span");
  heading.append(node("span", "row-title", def.title), node("span", "row-meta", [
    def.kind === "metric" ? "Metric" : "Earnings", cadence(def.config.interval_minutes), count + (count === 1 ? " source" : " sources"),
  ].join(" · ")));
  const mood = ["error", "partial"].includes(entry.status) ? "warn" : entry.status === "new" ? "new" : "";
  summary.append(heading, node("span", "tag " + mood, statusNames[entry.status] || entry.status));
  const body = node("div", "row-body");
  const header = node("div", "section-head");
  const edit = button("Edit configuration", "secondary", () => showEditor(entry, null, edit));
  const actions = node("div", "config-actions");
  const changes = node("a", "config-link", "Value history");
  changes.href = "./?changes=" + encodeURIComponent(entry.id);
  actions.append(changes, edit);
  header.append(node("h3", "", "Monitor settings"), actions);
  const pairs = [["Refresh", cadence(def.config.interval_minutes)], ["Last check", time(entry.last_checked)],
    ["Configuration validated", entry.validation?.at ? time(entry.validation.at) + (entry.validation.current === false ? " · earlier configuration" : "") : "No saved validation"]];
  for (const [key, label] of Object.entries(def.kind === "metric" ? metricFields : earningsFields)) {
    pairs.push([label, key.includes("pattern") ? code(def.config[key]) : def.config[key]]);
  }
  body.append(header, detailsList(pairs));
  def.sources.forEach((_, index) => body.append(sourceView(def, index, entry.validation?.current === false ? null : entry.validation)));
  row.append(summary, body);
  return row;
}
async function loadList(revealId) {
  const number = ++listRequest;
  const data = await api("api/configurations");
  if (number !== listRequest) return;
  const list = $("monitors");
  const expanded = new Set(Array.from(list.querySelectorAll("details[data-id][open]"), row => row.dataset.id));
  if (!listLoaded) {
    if (selectedId) expanded.add(selectedId);
    else if (data.configurations.length === 1) expanded.add(data.configurations[0].id);
  }
  if (revealId) expanded.add(revealId);
  listLoaded = true;
  list.replaceChildren();
  $("count").textContent = data.configurations.length;
  if (data.configurations.length) {
    list.append(...data.configurations.map(entry => configRow(entry, expanded)));
  } else {
    const empty = node("div", "saved-empty");
    empty.append(node("h3", "", "No monitors configured"), node("p", "", "Describe the figure or earnings release you want to follow."));
    list.append(empty);
  }
}

function extractionSignature(def) {
  const {interval_minutes, ...config} = def.config;
  return JSON.stringify([def.kind, config, def.sources.map(({label, discovered_from, ...rules}) => rules)]);
}
function markEdited() {
  dirty = true;
  needsRefinement = unmatchedRules !== null && unmatchedRules === extractionSignature(editing.definition);
  $("save-edit").disabled = needsRefinement;
  if ($("preview").childElementCount) {
    $("preview").className = "needs-review";
    $("preview").replaceChildren(node("p", "", needsRefinement
      ? "A verified match is still needed. Refine the matching text, source or extraction rules."
      : "Draft changed. Saving will check the current rules against each source."));
  }
  message($("edit-status"), "");
}
function field(label, raw, onChange, options = {}) {
  const wrap = node("label", "field" + (options.wide ? " wide" : ""));
  const input = node(options.options ? "select" : "input");
  if (options.options) {
    for (const [value, text] of options.options) {
      const option = node("option", "", text);
      option.value = value;
      input.append(option);
    }
  } else {
    input.type = options.type || "text";
    if (input.type === "number") { input.min = "1"; input.max = "525600"; input.step = "1"; }
    else input.maxLength = 4096;
    input.placeholder = options.placeholder || "";
    if (options.code) input.className = "code-field";
  }
  input.value = raw == null ? "" : String(raw);
  input.required = Boolean(options.required);
  input.disabled = Boolean(options.disabled);
  input.addEventListener(options.options ? "change" : "input", () => {
    onChange(input.value);
    markEdited();
  });
  wrap.append(node("span", "", label), input);
  return wrap;
}
function setField(target, key, value) {
  if (value.trim() || key === "title" || key === "url") target[key] = value;
  else delete target[key];
}
function boundField(target, key, options = {}) {
  return field(options.label || labels[key], target[key], value => setField(target, key, value),
    { code: key.includes("pattern") || key === "selector", ...options });
}
function group(label, fields) {
  const details = node("details", "field-group");
  const grid = node("div", "field-grid");
  grid.append(...fields);
  details.append(node("summary", "", label), grid);
  return details;
}
function renderMonitorFields() {
  const def = editing.definition;
  const container = $("monitor-fields");
  container.replaceChildren(boundField(def, "title", { label: "Monitor name", required: true, wide: true }),
    field("Type", def.kind, value => {
      def.kind = value;
      def.config = { interval_minutes: def.config.interval_minutes };
      def.sources = def.sources.map(({url, label}) => label ? {url, label} : {url});
      renderMonitorFields();
      renderSources();
    }, { options: [["metric", "Metric"], ["earnings", "Earnings watch"]] }),
    field("Refresh interval (minutes)", def.config.interval_minutes, value => {
      def.config.interval_minutes = value === "" ? null : Number(value);
    }, { type: "number", placeholder: "Manual refresh" }));
  const metric = def.kind === "metric";
  for (const key of metric ? ["anchor", "unit"] : ["company", "period"]) {
    container.append(boundField(def.config, key, {required: key !== "unit", placeholder: key === "period" ? "Q2 FY2027" : ""}));
  }
  const advanced = metric ? ["pattern", "period_pattern"] : ["event_anchor", "release_anchor", "date_pattern"];
  container.append(group("Extraction rules", advanced.map(key => boundField(def.config, key, { wide: true }))));
}
function renderSources() {
  const def = editing.definition;
  const target = $("source-fields");
  target.replaceChildren();
  def.sources.forEach((s, i) => {
    const source = node("div", "source-edit");
    const heading = node("div", "section-head");
    heading.append(node("h4", "", def.kind === "earnings" ? "Source " + (i + 1) : sourceTitle(def.sources, i, def.kind)));
    const actions = node("div", "source-actions");
    function reorder(by) {
      if (i + by < 0 || i + by >= def.sources.length) return;
      [def.sources[i], def.sources[i + by]] = [def.sources[i + by], def.sources[i]];
      markEdited(); renderSources();
      target.children[i + by].querySelector("input").focus();
    }
    if (def.sources.length > 1) {
      if (i) actions.append(button("Move up", "text-button", () => reorder(-1)));
      if (i < def.sources.length - 1) actions.append(button("Move down", "text-button", () => reorder(1)));
      actions.append(button("Remove", "text-button remove", () => {
        def.sources.splice(i, 1); markEdited(); renderSources();
        target.children[Math.min(i, def.sources.length - 1)].querySelector("input").focus();
      }));
    }
    heading.append(actions);
    const grid = node("div", "field-grid");
    grid.append(field("Source URL", s.url, value => {
      if (value !== s.url) delete s.discovered_from;
      s.url = value;
    }, { type: "url", required: true, wide: true, placeholder: "https://" }),
    boundField(s, "label", {placeholder: "Publisher name", wide: def.kind === "metric"}));
    if (def.kind === "earnings") grid.append(field("Source role", s.role || "both", value => { if ((s.role || "both") !== value) delete s.discovered_from; s.role = value; }, {
      options: [["both", "Calendar and results"], ["calendar", "Calendar"], ["results", "Results"]],
    }));
    if (def.kind === "metric") grid.append(boundField(s, "page_title", {wide: true, placeholder: "Optional text identifying the series or page"}));
    if (def.kind === "metric" || s.selector) grid.append(boundField(s, "selector", { wide: true, placeholder: "Discover from matching text" }));
    if (def.kind === "metric") {
      const table = group("Dated table columns", [
        node("p", "section-note wide", "Enter both headings to read the value from the latest dated row."),
        boundField(s, "table_column", {placeholder: "Publisher’s value heading"}),
        boundField(s, "date_column", {placeholder: "Publisher’s date heading"}),
      ]);
      table.open = Boolean(s.table_column || s.date_column);
      grid.append(table);
    }
    const keys = def.kind === "metric" ? Object.keys(metricFields) : ["event_anchor", "release_anchor", "date_pattern"];
    grid.append(group("Override monitor rules for this source", keys.map(key => boundField(s, key, {
      wide: key.includes("pattern"), placeholder: "Use monitor setting",
    }))));
    if (s.discovered_from) {
      const trail = node("p", "form-note");
      trail.append("Discovered from ", publicLink(s.discovered_from));
      grid.append(trail);
    }
    source.append(heading, grid);
    target.append(source);
  });
  $("add-source").disabled = def.sources.length >= 16;
}

function discoveryDetails(discovery, expanded = false) {
  if (!discovery) return null;
  const details = node("details", "discovery-details");
  details.open = expanded;
  details.append(node("summary", "", "Source search"));
  if (discovery.method) details.append(node("p", "", discovery.method));
  const list = node("ul");
  for (const candidate of discovery.candidates || []) {
    const item = node("li");
    if (candidate.label) item.append(node("strong", "", candidate.label));
    if (candidate.status) item.append(node("span", "candidate-status", candidate.status));
    if (candidate.url) {
      const address = node("div");
      address.append(publicLink(candidate.url));
      item.append(address);
    }
    if (candidate.method && candidate.method !== discovery.method) item.append(node("p", "", candidate.method));
    if (candidate.reason) item.append(node("p", "", candidate.reason));
    if (candidate.error) item.append(node("p", "issue-message", candidate.error));
    list.append(item);
  }
  if (list.childElementCount) details.append(list);
  return details;
}
function renderPreview(proposal) {
  const panel = $("preview");
  panel.replaceChildren();
  panel.className = "";
  if (!proposal) return;
  const obs = proposal.preview;
  panel.classList.toggle("needs-review", !obs);
  panel.append(node("h3", "", obs ? "Source preview" : "Refine the draft"));
  if (proposal.message) panel.append(node("p", "", proposal.message));
  if (obs) {
    const sample = obs.value ?? obs.event_at;
    if (sample != null) panel.append(node("p", "", [sample, obs.unit, obs.period].filter(v => v != null).join(" ")));
    if (obs.report_url) panel.append(publicLink(obs.report_url));
    if (obs.excerpt) panel.append(node("blockquote", "", obs.excerpt));
    if (obs.url) panel.append(detailsList([["Publisher page", publicLink(obs.url)]]));
    if (obs.scope_url && obs.scope_excerpt) panel.append(detailsList([
      ["Series definition", publicLink(obs.scope_url)], ["Supporting passage", obs.scope_excerpt],
    ]));
    if (obs.selector || obs.html_tag) panel.append(detailsList([
      ["HTML tag", code(obs.html_tag)], ["HTML locator", code(obs.selector)],
    ]));
  } else {
    panel.append(node("p", "", "Edit the fields below or refine the request before saving."));
  }
  const details = discoveryDetails(proposal.discovery);
  if (details) panel.append(details);
}
function showEditor(entry, proposal, trigger) {
  editing = { id: entry?.id, revision: entry?.revision, definition: clone(proposal?.definition || entry.definition) };
  dirty = false;
  needsRefinement = Boolean(proposal && !proposal.preview);
  unmatchedRules = needsRefinement ? extractionSignature(editing.definition) : null;
  openEditorButton = trigger;
  $("editor-title").textContent = entry ? "Edit configuration" : "Review configuration";
  renderPreview(proposal);
  renderMonitorFields();
  renderSources();
  message($("edit-status"), "");
  $("save-edit").disabled = needsRefinement;
  modal.showModal();
}
function closeEditor() {
  if (busy) return;
  modal.close();
}
function setBusy(value) {
  busy = value;
  $("edit-body").disabled = value;
  $("cancel-edit").disabled = value;
  $("close-editor").disabled = value;
  $("save-edit").disabled = value || needsRefinement;
  $("save-edit").textContent = value ? "Validating…" : "Validate and save";
}
$("edit-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy || !editing || needsRefinement) return;
  setBusy(true);
  message($("edit-status"), "Checking each configured source…");
  try {
    const data = await api("api/configurations/save", editing);
    selectedId = data.monitor.id;
  } catch (error) {
    message($("edit-status"), (error.status === 409 ? "Configuration conflict. " : "Could not save. ") + error.message, true);
    setBusy(false);
    if (Array.isArray(error.checks) && error.checks.length) {
      const checks = node("details", "validation-detail");
      checks.append(node("summary", "", "Validation by source"));
      const list = node("ul");
      for (const check of error.checks) list.append(node("li", "", check.url + " · " + (check.error || check.outcome)));
      checks.append(list);
      $("edit-status").append(checks);
    }
    if (error.status === 409) {
      const reload = button("Load saved settings", "text-button", async () => {
        const original = editing;
        reload.disabled = true;
        try {
          const {configurations} = await api("api/configurations");
          if (editing !== original || !modal.open) return;
          const current = configurations.find(config => config.id === original.id);
          if (!current) throw new Error("This configuration is no longer available.");
          const opener = openEditorButton;
          modal.close();
          showEditor(current, null, opener);
        } catch (problem) {
          if (editing === original && modal.open) message($("edit-status"), problem.message, true);
        }
      });
      $("edit-status").append(document.createTextNode(" "), reload);
    }
    return;
  }
  setBusy(false);
  dirty = false;
  const wasNew = !editing.id;
  modal.close();
  if (wasNew) {
    $("propose-form").reset();
    $("discovery-result").replaceChildren();
    message($("propose-status"), "Leave the link blank to find a public source for your question.");
  }
  message($("notice"), "Configuration validated and saved.");
  try {
    await loadList(selectedId);
    document.querySelector('details[data-id="' + CSS.escape(selectedId) + '"] > summary')?.focus();
  } catch (error) {
    message($("notice"), "Saved. Could not refresh the list. " + error.message, true);
  }
});
$("propose-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (proposalBusy) return;
  proposalBusy = true;
  const form = event.currentTarget;
  const controls = Array.from(form.elements);
  controls.forEach(control => { control.disabled = true; });
  const submit = form.querySelector("button");
  const url = form.elements.url.value.trim();
  const input = { intent: form.elements.intent.value.trim() };
  if (url) input.url = url;
  $("discovery-result").replaceChildren();
  message($("propose-status"), url ? "Reading the source and matching your request…" : "Finding a publisher and checking its page for the requested reading…");
  try {
    const proposal = await api("api/configurations/propose", input);
    if (!proposal.definition || (!url && !proposal.preview)) {
      message($("propose-status"), (proposal.message || "No verified source found.") + " Refine your question or add a source link and try again.", true);
      const details = discoveryDetails(proposal.discovery, true);
      if (details) $("discovery-result").append(details);
      return;
    }
    showEditor(null, proposal, submit);
    message($("propose-status"), "You can refine the request and preview it again.");
  } catch (error) {
    message($("propose-status"), "Could not generate a draft. " + error.message, true);
  } finally {
    controls.forEach(control => { control.disabled = false; });
    proposalBusy = false;
  }
});
$("add-source").addEventListener("click", () => {
  if (editing.definition.sources.length >= 16) return;
  editing.definition.sources.push({url: ""});
  markEdited(); renderSources();
  $("source-fields").lastElementChild.querySelector("input").focus();
});
$("cancel-edit").addEventListener("click", closeEditor);
$("close-editor").addEventListener("click", closeEditor);
modal.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
modal.addEventListener("close", () => {
  if (modal.open) return;
  editing = null;
  dirty = false;
  openEditorButton?.focus({preventScroll: true});
});
window.addEventListener("beforeunload", event => {
  if (dirty || busy) { event.preventDefault(); event.returnValue = ""; }
});
function reloadSaved() {
  if (document.hidden || modal.open) return;
  loadList().catch(error => {
    if (listLoaded) message($("notice"), "Could not refresh configurations. " + error.message, true);
    else $("monitors").replaceChildren(node("p", "panel-message issue-message", "Could not load configurations. " + error.message));
  });
}
document.addEventListener("visibilitychange", reloadSaved);
window.addEventListener("focus", reloadSaved);
reloadSaved();
if (location.hash === "#new-monitor") {
  window.addEventListener("load", () => requestAnimationFrame(() => $("propose-form").elements.intent.focus()), { once: true });
}
