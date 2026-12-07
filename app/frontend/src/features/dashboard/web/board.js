import { api } from "./api.js";

const $ = (id) => document.getElementById(id);
const surface = $("surface");
const viewport = $("viewport");
const modal = $("details");
const modalBody = $("dialog-content");
const mobile = window.matchMedia("(max-width: 580px)");
const stampFormatter = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium", timeStyle: "short",
});
const dayFormatter = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });
const statusNames = { ok: "Checked", new: "Awaiting first check", error: "Check failed", partial: "Partial check" };
const arrows = new Set(["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"]);
let state = { monitors: [], notifications: [] };
let snapshot = "";
let requestNumber = 0;
let refreshing = false;
let moving = false;
let motion = null;
let mode = mobile.matches ? "list" : "canvas";
let userSelectedView = false;
let dialogNumber = 0;
let failedLoad = false;
let requestedHistory = new URLSearchParams(location.search).get("changes");
const alertPreference = "dashboard.desktop.enabled.v1";
const alertReceipts = "dashboard.desktop.delivered.v1";
let alertStorageAvailable = true;
let permissionPending = false;

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}
function btn(label, className, onClick) {
  const node = el("button", className, label);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}
function publicLink(raw, label) {
  try {
    const url = new URL(raw);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) return null;
    const link = el("a", "", label || url.href);
    link.href = url.href;
    link.rel = "noopener noreferrer";
    link.target = "_blank";
    return link;
  } catch { return null; }
}
function dateTime(value) {
  if (!value) return "";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    const date = new Date(value + "T00:00:00Z");
    return Number.isNaN(date.getTime()) ? value : dayFormatter.format(date);
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : stampFormatter.format(date);
}
function feedback(message, error = false) {
  const node = $("feedback");
  node.textContent = message;
  node.classList.toggle("error", error);
  node.hidden = !message;
}
function plural(number, singular, pluralForm = singular + "s") {
  return number + " " + (number === 1 ? singular : pluralForm);
}
function configFor(monitor) { return monitor.config || {}; }
function cadence(monitor) {
  const minutes = configFor(monitor).interval_minutes;
  if (!minutes) return "Manual refresh";
  if (minutes % 1440 === 0) return "Every " + plural(minutes / 1440, "day");
  if (minutes % 60 === 0) return "Every " + plural(minutes / 60, "hour");
  return "Every " + plural(minutes, "minute");
}
function latestText(monitor) {
  const observation = monitor.latest;
  if (monitor.kind === "earnings") {
    if (observation?.report_url) return "Results available";
    return dateTime(observation?.event_at) || "Date pending";
  }
  return String(observation?.value ?? "Awaiting figure");
}
function openDialog(title) {
  dialogNumber++;
  $("dialog-title").textContent = title;
  modalBody.replaceChildren();
  if (!modal.open) modal.showModal();
}
function help() {
  openDialog("Add from chat");
  modalBody.append(el("p", "", "Open this project in chat and describe what to watch. Name the figure or reporting period. You can add a preferred source."));
  modalBody.append(el("h3", "", "Track a figure"), el("blockquote", "", "“Track the annual change in US headline CPI. Check every 24 hours.”"));
  modalBody.append(el("h3", "", "Watch for earnings"), el("blockquote", "", "“Watch [company]’s [fiscal quarter] earnings. Find the release date and alert me when the report is available.”"));
  modalBody.append(el("p", "", "You can also ask chat to refresh one monitor, refresh everything, or change a timer."));
}
function definitionList(pairs) {
  const list = el("dl");
  for (const [label, value] of pairs) {
    if (value === undefined || value === null || value === "") continue;
    const dd = el("dd");
    dd.append(value instanceof Node ? value : String(value));
    list.append(el("dt", "", label), dd);
  }
  return list;
}
function issueList(issues) {
  const list = el("ul", "issue");
  for (const issue of issues || []) list.append(el("li", "", issue));
  return list;
}
function metricRules(settings) {
  return definitionList([
    ["Page title or heading", settings.page_title], ["Text anchor", settings.anchor],
    ["Value column heading", settings.table_column], ["Date column heading", settings.date_column],
    ["Value rule", settings.table_column ? "Value in the newest dated row" : settings.pattern ? el("code", "", settings.pattern) : "One numeric value beside the anchor"],
    ["Period rule", settings.date_column ? "Date in the same row" : settings.period_pattern ? el("code", "", settings.period_pattern) : "One recognizable period in the matched text"],
  ]);
}
function evidence(parent, obs, heading) {
  if (!obs) return;
  parent.append(el("h3", "", heading));
  if (obs.excerpt) parent.append(el("blockquote", "", obs.excerpt));
  const source = publicLink(obs.url, obs.url);
  parent.append(definitionList([
    ["Publisher", obs.label], ["Source", source], ["Source role", obs.source_type],
    ["Method", obs.method], ["HTML locator", obs.selector ? el("code", "", obs.selector) : null],
    ["Unit basis", obs.unit_basis],
    ["Period", obs.period], ["Retrieved", dateTime(obs.fetched_at)],
    ["SHA-256", obs.sha256 ? el("code", "", obs.sha256) : null],
  ]));
  if (obs.anchor) parent.append(metricRules(obs));
}
function showEvidence(monitor) {
  openDialog(monitor.title);
  const settings = el("a", "config-link", "View configuration");
  settings.href = "configurations?id=" + encodeURIComponent(monitor.id);
  modalBody.append(settings);
  const obs = monitor.latest || {};
  const config = configFor(monitor);
  const report = publicLink(obs.report_url, "Open publisher’s report");
  modalBody.append(definitionList([
    ["Status", statusNames[monitor.status] || monitor.status], ["Last check", dateTime(monitor.last_checked)],
    ["Refresh", cadence(monitor)], ["Next check", dateTime(monitor.next_due)], ["Company", config.company],
    ["Period", obs.period || config.period], ["Value", obs.value === undefined ? null : [obs.value, obs.unit].filter(v => v !== undefined && v !== null).join(" ")],
    ["Release date", dateTime(obs.event_at)], ["Report", report],
  ]));
  if (monitor.issues?.length) modalBody.append(el("h3", "", "Latest check issues"), issueList(monitor.issues));
  if (monitor.kind === "metric" && !obs.anchor) modalBody.append(el("h3", "", "Configured extraction"), metricRules(config));
  const labels = { event_at: "Earnings date evidence", report_url: "Published report evidence", value: "Figure evidence" };
  const items = Object.entries(obs.evidence || {}).filter(([, item]) => item && typeof item === "object");
  if (items.length) {
    for (const [key, item] of items) evidence(modalBody, item, labels[key] || "Source evidence");
  } else if (monitor.latest) {
    evidence(modalBody, obs, "Source evidence");
  }
  if (monitor.sources?.length) {
    modalBody.append(el("h3", "", "Configured sources"));
    const list = el("ul");
    for (const [index, source] of monitor.sources.entries()) {
      const item = el("li");
      const link = publicLink(source.url, source.label || source.url);
      if (link) item.append(link);
      item.append(" · " + (source.discovered_from ? "Discovered fallback" : index ? "Fallback" : "Primary"));
      if (source.role) item.append(" · " + source.role);
      if (monitor.kind === "metric" && (source.page_title || source.table_column || source.date_column || source.anchor || source.pattern || source.period_pattern)) {
        const overrides = el("details", "attempts");
        overrides.append(el("summary", "", "Source extraction rules"), metricRules({ ...config, ...source }));
        item.append(overrides);
      }
      if (source.selector) {
        const locator = el("div");
        locator.append(el("code", "", source.selector));
        item.append(locator);
      }
      const origin = publicLink(source.discovered_from, "Discovery page");
      if (origin) item.append(origin);
      list.append(item);
    }
    modalBody.append(list);
  }
  modalBody.append(checkHistory(monitor));
}
function checkHistory(monitor) {
  const historyBlock = el("div", "history");
  const load = btn("View check history", "secondary", async () => {
    const request = dialogNumber;
    load.disabled = true;
    try {
      const { history } = await api("api/history?id=" + encodeURIComponent(monitor.id));
      if (!modal.open || request !== dialogNumber) return;
      historyBlock.replaceChildren(el("h3", "", "Check history"));
      if (!history.length) historyBlock.append(el("p", "", "No completed checks."));
      const list = el("ol");
      for (const record of history) {
        const item = el("li", "", dateTime(record.at) + " · " + (statusNames[record.status] || record.status));
        const old = record.observation;
        if (old) {
          const summary = old.value ?? (old.report_url ? "Report available" : dateTime(old.event_at));
          if (summary !== undefined && summary !== "") item.append(el("p", "", [summary, old.unit, old.period].filter(v => v != null).join(" ")));
          const link = publicLink(old.url, old.label || old.url);
          if (link) item.append(link);
        }
        if (record.issues?.length) item.append(issueList(record.issues));
        if (record.attempts?.length) {
          const attempts = el("details", "attempts");
          attempts.append(el("summary", "", plural(record.attempts.length, "source checked", "sources checked")));
          const sources = el("ul");
          for (const attempt of record.attempts) {
            const row = el("li");
            const url = publicLink(attempt.url);
            if (url) row.append(url);
            row.append(" · " + [attempt.source_type, attempt.outcome].filter(Boolean).join(" · "));
            if (attempt.reason) row.append(el("p", "issue", attempt.reason));
            sources.append(row);
          }
          attempts.append(sources);
          item.append(attempts);
        }
        list.append(item);
      }
      historyBlock.append(list);
    } catch (error) {
      if (request !== dialogNumber) return;
      load.disabled = false;
      historyBlock.replaceChildren(load, el("p", "issue", error.message));
    }
  });
  historyBlock.append(load);
  return historyBlock;
}
function historyTime(stamp) {
  const date = new Date(stamp);
  const text = Number.isNaN(date.getTime()) ? stamp : date.toLocaleString(undefined, {dateStyle: "medium", timeStyle: "medium"});
  const time = el("time", "", text);
  time.dateTime = stamp;
  time.title = stamp;
  return time;
}
function changeReading(obs, heading, recordedAt) {
  const box = el("section", "change-reading");
  const value = [obs.value, obs.unit].filter(v => v !== null && v !== undefined && v !== "").join(" ");
  box.append(el("h4", "", heading), el("p", "reading-value", value));
  if (obs.period) box.append(el("p", "reading-period", obs.period));
  if (obs.fetched_at || recordedAt) {
    const observed = el("p", "observation-time", obs.fetched_at ? "Observed " : "Recorded ");
    observed.append(historyTime(obs.fetched_at || recordedAt));
    box.append(observed);
  }
  const link = publicLink(obs.url, obs.label || obs.url);
  if (link) box.append(link);
  return box;
}
async function showChanges(monitor) {
  openDialog("Value history · " + monitor.title);
  const request = dialogNumber;
  const content = el("div", "value-history");
  const loading = el("p", "", "Loading recorded readings…");
  loading.setAttribute("role", "status");
  content.append(loading);
  modalBody.append(content, checkHistory(monitor));
  try {
    const {changes} = await api("api/changes?id=" + encodeURIComponent(monitor.id));
    if (!modal.open || request !== dialogNumber) return;
    if (!changes.length) {
      content.replaceChildren(el("p", "", "No verified numeric readings have been recorded for this monitor."));
      return;
    }
    const count = changes.filter(item => item.kind === "change").length;
    const list = el("ol", "changes-list");
    for (const change of changes) {
      const item = el("li", "change-entry");
      const head = el("div", "change-head");
      const label = change.kind === "initial" ? "First reading" : change.kind === "new_series" ? "New series" : "Value changed";
      head.append(el("h3", "", label));
      if (change.at) head.append(historyTime(change.at));
      const readings = el("div", "change-readings");
      if (change.previous && change.kind === "change") readings.append(changeReading(change.previous, "Previous", change.previous_at));
      readings.append(changeReading(change.current, change.kind === "change" ? "Updated" : "Starting value", change.at));
      item.append(head, readings);
      list.append(item);
    }
    content.replaceChildren(el("p", "history-count", plural(count, "recorded change") + " · Newest first"), list);
  } catch (error) {
    if (!modal.open || request !== dialogNumber) return;
    content.replaceChildren(el("p", "issue", "Could not load value history. " + error.message),
      btn("Try again", "secondary", () => showChanges(monitor)));
  }
}
function cut(tag, cls, value) {
  const node = el(tag, "cut " + cls, value);
  node.title = value;
  return node;
}
function setPosition(card, pos) {
  card.style.left = pos.x + "px";
  card.style.top = pos.y + "px";
}
function position(monitor) {
  return { x: Number(monitor.position?.x) || 0, y: Number(monitor.position?.y) || 0 };
}
function sizeSurface(override) {
  if (mode === "list" || !state.monitors.length) {
    surface.style.width = "";
    surface.style.height = "";
    return;
  }
  let width = 0, height = 0;
  for (const monitor of state.monitors) {
    const p = override?.id === monitor.id ? override.pos : position(monitor);
    width = Math.max(width, p.x + 308);
    height = Math.max(height, p.y + 254);
  }
  surface.style.width = width + "px";
  surface.style.height = height + "px";
}
function synchronizeResponsiveMode() {
  if (userSelectedView || motion || moving) return;
  const next = mobile.matches ? "list" : "canvas";
  if (next === mode) return;
  mode = next;
  if (snapshot) render();
}
function beginMotion(monitor, card, type) {
  if (moving || motion || mode !== "canvas") return false;
  requestNumber++;
  const start = position(monitor);
  motion = { monitor, card, type, start, pos: { ...start } };
  card.classList.add("dragging");
  return true;
}
function changePosition(x, y) {
  motion.pos = { x: Math.max(0, Math.round(x)), y: Math.max(0, Math.round(y)) };
  setPosition(motion.card, motion.pos);
  sizeSurface({ id: motion.monitor.id, pos: motion.pos });
}
async function finishMove(cancel = false) {
  if (!motion) return;
  const { monitor, card, pos, start } = motion;
  motion = null;
  card.classList.remove("dragging");
  if (cancel || (start.x === pos.x && start.y === pos.y)) {
    setPosition(card, start); sizeSurface(); synchronizeResponsiveMode(); return;
  }
  moving = true;
  try {
    await api("api/move", { id: monitor.id, ...pos });
    monitor.position = pos;
    snapshot = JSON.stringify(state);
    feedback("Position saved for " + monitor.title + ".");
  } catch (error) {
    setPosition(card, start);
    feedback("Could not save position. " + error.message, true);
  } finally {
    moving = false;
    synchronizeResponsiveMode();
    sizeSurface();
    await loadBoard();
  }
}
function attachMove(grip, card, monitor) {
  grip.title = "Drag to move, or focus and use the arrow keys. Hold Shift for larger steps.";
  grip.setAttribute("aria-label", "Move " + monitor.title + ". Use arrow keys to reposition.");
  grip.addEventListener("pointerdown", (event) => {
    if (!event.isPrimary || event.button !== 0 || !beginMotion(monitor, card, "pointer")) return;
    const rect = card.getBoundingClientRect();
    motion.offset = { x: event.clientX - rect.left, y: event.clientY - rect.top };
    grip.setPointerCapture(event.pointerId);
  });
  grip.addEventListener("pointermove", (event) => {
    if (motion?.card !== card || motion.type !== "pointer" || !grip.hasPointerCapture(event.pointerId)) return;
    const bounds = surface.getBoundingClientRect();
    changePosition(event.clientX - bounds.left - motion.offset.x, event.clientY - bounds.top - motion.offset.y);
    const view = viewport.getBoundingClientRect();
    const edge = 35, step = 18;
    viewport.scrollBy(event.clientX > view.right - edge ? step : event.clientX < view.left + edge ? -step : 0,
      event.clientY > view.bottom - edge ? step : event.clientY < view.top + edge ? -step : 0);
  });
  grip.addEventListener("pointerup", () => { if (motion?.card === card && motion.type === "pointer") finishMove(); });
  grip.addEventListener("pointercancel", () => { if (motion?.card === card) finishMove(true); });
  grip.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && motion?.card === card) { finishMove(true); return; }
    if (!arrows.has(event.key)) return;
    event.preventDefault();
    if (!motion && !beginMotion(monitor, card, "keyboard")) return;
    if (motion.card !== card || motion.type !== "keyboard") return;
    const step = event.shiftKey ? 48 : 8;
    const dx = event.key === "ArrowLeft" ? -step : event.key === "ArrowRight" ? step : 0;
    const dy = event.key === "ArrowUp" ? -step : event.key === "ArrowDown" ? step : 0;
    changePosition(motion.pos.x + dx, motion.pos.y + dy);
    card.scrollIntoView({ block: "nearest", inline: "nearest" });
  });
  grip.addEventListener("keyup", (event) => {
    if (arrows.has(event.key) && motion?.card === card && motion.type === "keyboard") finishMove();
  });
  grip.addEventListener("blur", () => { if (motion?.card === card && motion.type === "keyboard") finishMove(); });
}
function cardFor(monitor) {
  const isEarnings = monitor.kind === "earnings";
  const obs = monitor.latest || {};
  const card = el("article", "card " + (isEarnings ? "earnings" : "metric"));
  card.dataset.monitor = monitor.id;
  if (mode === "canvas") setPosition(card, position(monitor));
  const head = el("div", "card-head");
  head.append(el("span", "kind", isEarnings ? "Earnings" : "Metric"));
  const grip = btn("⠿", "grip", () => {});
  attachMove(grip, card, monitor);
  head.append(grip);
  const amount = cut("div", "value", latestText(monitor));
  if (!isEarnings && obs.value != null && obs.unit && !String(obs.value).endsWith(obs.unit)) {
    amount.append(el("span", "unit", obs.unit));
    amount.title += " " + obs.unit;
  }
  const periodSource = [obs.period || configFor(monitor).period, obs.label || (obs.url ? publicLink(obs.url)?.hostname : "")].filter(Boolean).join(" · ");
  const monitorStatus = monitor.status;
  const current = (statusNames[monitorStatus] || monitorStatus || "Unknown") +
    (monitorStatus === "error" && monitor.latest ? " · showing last observation" : "");
  const tagClass = monitorStatus === "new" ? "new" : (monitorStatus === "error" || monitorStatus === "partial") ? "warn" : "";
  const status = el("div", "status");
  status.append(el("span", "tag " + tagClass, current));
  const foot = el("div", "card-foot");
  const evidenceButton = btn("Source details", "text-button", () => showEvidence(monitor));
  evidenceButton.dataset.focus = "details";
  grip.dataset.focus = "grip";
  const refreshButton = btn("Refresh", "text-button refresh-one", () => refresh(monitor));
  refreshButton.dataset.focus = "refresh";
  refreshButton.disabled = refreshing;
  foot.append(evidenceButton);
  if (!isEarnings) {
    const historyButton = btn("Value history", "text-button", () => showChanges(monitor));
    historyButton.dataset.focus = "history";
    foot.append(historyButton);
  }
  foot.append(refreshButton);
  card.append(head, cut("h3", "", monitor.title), amount);
  if (periodSource) card.append(cut("p", "meta", periodSource));
  const timing = monitor.last_checked ? "Checked " + dateTime(monitor.last_checked) : cadence(monitor);
  card.append(cut("p", "meta", timing), status, foot);
  return card;
}
function renderEvents() {
  const monitors = state.monitors.filter(monitor => monitor.kind === "earnings");
  const eventTime = m => m.latest?.event_at;
  monitors.sort((a, b) => {
    if (Boolean(a.latest?.report_url) !== Boolean(b.latest?.report_url)) return a.latest?.report_url ? 1 : -1;
    const timeA = eventTime(a), timeB = eventTime(b);
    if (!timeA || !timeB) return timeA ? -1 : timeB ? 1 : a.title.localeCompare(b.title);
    const delta = new Date(timeA) - new Date(timeB);
    return (a.latest?.report_url ? -delta : delta) || a.title.localeCompare(b.title);
  });
  const target = $("events");
  target.replaceChildren();
  $("event-count").textContent = monitors.length;
  if (!monitors.length) { target.append(el("p", "empty", "No earnings on watch.")); return; }
  const list = el("div", "side-list");
  for (const monitor of monitors) {
    const item = el("article", "side-item");
    item.append(el("p", "date", dateTime(eventTime(monitor)) || "Date pending"),
      el("h3", "", monitor.title));
    const report = publicLink(monitor.latest?.report_url, "Open report");
    if (report) item.append(report);
    item.append(btn("Details", "text-button", () => showEvidence(monitor)));
    list.append(item);
  }
  target.append(list);
}
async function markRead(id, button) {
  if (button) button.disabled = true;
  try { await api("api/read", { id }); await loadBoard(); }
  catch (error) { if (button) button.disabled = false; feedback("Could not mark notification as read. " + error.message, true); }
}
function alertsEnabled() {
  if (!("Notification" in window) || !alertStorageAvailable || Notification.permission !== "granted") return false;
  try { return localStorage.getItem(alertPreference) === "on"; }
  catch { alertStorageAvailable = false; return false; }
}
function updateAlertsControl() {
  if (!("Notification" in window) || !window.isSecureContext) return;
  const button = $("desktop-alerts");
  const enabled = alertsEnabled();
  const blocked = Notification.permission === "denied";
  const text = !alertStorageAvailable ? "Unavailable" : blocked ? "Blocked" : enabled ? "On" : "Off";
  button.textContent = text;
  button.setAttribute("aria-pressed", String(enabled));
  button.disabled = !snapshot || !alertStorageAvailable || blocked || permissionPending;
  button.title = blocked ? "Change the notification permission for this site in your browser."
    : "Show new notifications on this device while the board is open.";
  $("alerts-control").hidden = false;
}
async function toggleAlerts() {
  const enable = !alertsEnabled();
  permissionPending = true;
  updateAlertsControl();
  try {
    const permission = enable && Notification.permission === "default" ? await Notification.requestPermission() : Notification.permission;
    if (enable && permission !== "granted") {
      feedback("Desktop alerts are off. Notifications remain available on the board.");
      return;
    }
    localStorage.setItem(alertPreference, enable ? "on" : "off");
    feedback(enable ? "Desktop alerts are on while this board is open." : "Desktop alerts are off.");
  } catch (error) {
    feedback("Could not save desktop alerts. " + error.message, true);
  } finally { permissionPending = false; updateAlertsControl(); }
}
async function deliverAlerts(incoming) {
  if (!incoming.length || !alertsEnabled()) return;
  function send() {
    if (!alertsEnabled()) return;
    const receipts = JSON.parse(localStorage.getItem(alertReceipts) || "{}");
    // Each monitor has a stable ID and monotonically increasing integer notice IDs.
    for (const notice of incoming.sort((a, b) => a.id - b.id)) {
      if (!Number.isSafeInteger(notice.id) || notice.id <= (receipts[notice.monitor_id] || 0)) continue;
      const toast = new Notification(notice.title, { body: notice.message, tag: "dashboard-" + notice.monitor_id + "-" + notice.id });
      receipts[notice.monitor_id] = notice.id;
      localStorage.setItem(alertReceipts, JSON.stringify(receipts));
      toast.onclick = () => {
        window.focus();
        const report = publicLink(notice.report_url);
        if (report) report.click();
        else {
          const monitor = state.monitors.find(m => m.id === notice.monitor_id);
          if (monitor) showEvidence(monitor);
        }
        toast.close();
        markRead(notice.id);
      };
    }
  }
  try {
    if (navigator.locks) await navigator.locks.request("dashboard-desktop-alerts", send);
    else send();
  } catch (error) {
    try { localStorage.setItem(alertPreference, "off"); }
    catch { alertStorageAvailable = false; }
    updateAlertsControl();
    feedback("Desktop alerts unavailable. Notifications are saved on the board. " + error.message, true);
  }
}
function renderNotifications() {
  const target = $("notifications");
  const wereOpen = target.querySelector("details")?.open;
  target.replaceChildren();
  const distinct = [...new Map(state.notifications.map(n => [String(n.id), n])).values()];
  distinct.sort((a, b) => String(b.created_at).localeCompare(String(a.created_at)));
  const unread = distinct.filter(n => !n.read);
  $("unread").textContent = unread.length;
  $("unread").title = plural(unread.length, "unread notification");
  if (!unread.length) target.append(el("p", "empty", "No unread notifications."));
  const readList = el("details", "read-list");
  readList.open = Boolean(wereOpen);
  const unreadItems = el("div", "side-list"), readItems = el("div", "side-list");
  for (const notification of distinct) {
    const item = el("article", "side-item");
    item.append(el("p", "date", dateTime(notification.created_at)), el("h3", "", notification.title));
    if (notification.message) item.append(el("p", "", notification.message));
    const link = publicLink(notification.report_url, "Open report");
    if (link) item.append(link);
    if (!notification.read) {
      const button = btn("Mark read", "text-button", () => markRead(notification.id, button));
      item.append(button);
    }
    (notification.read ? readItems : unreadItems).append(item);
  }
  if (unreadItems.childElementCount) target.append(unreadItems);
  if (readItems.childElementCount) {
    readList.append(el("summary", "", "Read notifications (" + readItems.childElementCount + ")"), readItems);
    target.append(readList);
  }
}
function render() {
  const active = document.activeElement;
  const focusId = active?.closest("[data-monitor]")?.dataset.monitor;
  const focusKey = active?.dataset.focus;
  surface.replaceChildren();
  surface.className = "surface";
  const monitors = state.monitors;
  sizeSurface();
  $("count").textContent = plural(monitors.length, "monitor");
  $("view-canvas").setAttribute("aria-pressed", String(mode === "canvas"));
  $("view-list").setAttribute("aria-pressed", String(mode === "list"));
  $("refresh-all").disabled = !monitors.length || refreshing;
  if (monitors.length) {
    surface.classList.toggle("list", mode === "list");
    const sorted = [...monitors].sort((a, b) => position(a).y - position(b).y || position(a).x - position(b).x);
    for (const monitor of sorted) surface.append(cardFor(monitor));
  } else {
    surface.classList.add("empty");
    const box = el("div", "empty-box");
    const add = el("a", "primary board-add", "Create a monitor");
    add.href = "configurations#new-monitor";
    box.append(el("h2", "", "Add your first monitor"), el("p", "", "Ask a question about the figure or earnings release you want to watch."), add);
    surface.append(box);
  }
  if (focusId && focusKey && !modal.open) {
    surface.querySelector('[data-monitor="' + CSS.escape(focusId) + '"] [data-focus="' + CSS.escape(focusKey) + '"]')?.focus({ preventScroll: true });
  }
  renderEvents();
  renderNotifications();
}
async function loadBoard() {
  if (motion || moving) return;
  const seq = ++requestNumber;
  try {
    const data = await api("api/board");
    if (seq !== requestNumber || motion || moving) return;
    const next = JSON.stringify(data);
    if (failedLoad) feedback("");
    failedLoad = false;
    if (next === snapshot) { updateAlertsControl(); return; }
    const oldNotices = new Set(state.notifications.map(n => n.monitor_id + "-" + n.id));
    const incoming = snapshot ? data.notifications.filter(n => !n.read && !oldNotices.has(n.monitor_id + "-" + n.id)) : [];
    state = data;
    snapshot = next;
    render();
    if (requestedHistory) {
      const monitor = data.monitors.find(item => item.id === requestedHistory);
      requestedHistory = null;
      if (monitor) showChanges(monitor);
      else feedback("The requested monitor could not be found.", true);
    }
    updateAlertsControl();
    await deliverAlerts(incoming);
  } catch (error) {
    if (seq !== requestNumber) return;
    feedback("Could not load the board. " + error.message, true);
    failedLoad = true;
    if (!snapshot) $("count").textContent = "Board unavailable";
  }
}
async function refresh(monitor) {
  if (refreshing) return;
  refreshing = true;
  $("refresh-all").disabled = true;
  document.querySelectorAll(".refresh-one").forEach(button => { button.disabled = true; });
  feedback(monitor ? "Checking " + monitor.title + "…" : "Checking all monitors…");
  try {
    const { results } = await api("api/refresh", monitor ? { id: monitor.id } : {});
    await loadBoard();
    if (!failedLoad) {
      const skipped = results.filter(item => item.status === "skipped");
      const completed = results.length - skipped.length;
      const issues = results.filter(item => ["error", "partial"].includes(item.status));
      const summary = completed ? [plural(completed, "check") + " finished."] : [];
      if (skipped.length) {
        const why = [...new Set(skipped.map(item => item.reason).filter(Boolean))].join(", ");
        summary.push(plural(skipped.length, "check") + " skipped" + (why ? " (" + why + ")." : "."));
      }
      if (issues.length) summary.push(plural(issues.length, "monitor") + " with issues. Open source details for the evidence.");
      feedback(summary.join(" ") || "No monitors to refresh.", issues.length > 0);
    }
  } catch (error) { feedback("Refresh failed. " + error.message, true); }
  finally {
    refreshing = false;
    $("refresh-all").disabled = !state.monitors.length;
    document.querySelectorAll(".refresh-one").forEach(button => { button.disabled = false; });
  }
}

$("today").textContent = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short", day: "numeric", year: "numeric" }).format(new Date());
document.querySelector('[data-command="help"]').addEventListener("click", help);
modal.querySelector(".close").addEventListener("click", () => modal.close());
modal.addEventListener("click", event => {
  if (event.target !== modal) return;
  const box = modal.getBoundingClientRect();
  if (event.clientX < box.left || event.clientX > box.right || event.clientY < box.top || event.clientY > box.bottom) modal.close();
});
$("refresh-all").addEventListener("click", () => refresh());
$("desktop-alerts").addEventListener("click", toggleAlerts);
window.addEventListener("storage", event => { if (!event.key || event.key === alertPreference) updateAlertsControl(); });
for (const view of ["canvas", "list"]) {
  $("view-" + view).addEventListener("click", () => {
    if (motion || moving || !snapshot) return;
    userSelectedView = true;
    mode = view; render();
  });
}
mobile.addEventListener("change", synchronizeResponsiveMode);
document.addEventListener("visibilitychange", () => { if (!document.hidden && !refreshing) loadBoard(); });
window.setInterval(() => { if ((!document.hidden || alertsEnabled()) && !refreshing) loadBoard(); }, 15000);
loadBoard();
