"use strict";
const el = id => document.getElementById(id);
const main = el("main");
const dlg = el("dialog");
const levels = ["domain", "field", "subject", "topic", "focus"];
const levelName = level => level[0].toUpperCase() + level.slice(1);
const state = { items: [], tagsByLevel: {}, allTags: [], inventorySearch: "", view: "library", search: "", filter: "all", sort: "recent", level: "domain", tag: "", review: null, loaded: false };
const shapes = {
    brand: '<path d="M3 5.3c3.5-.8 6.5.2 9 2.3 2.5-2.1 5.5-3.1 9-2.3v13.1c-3.5-.8-6.5.2-9 2.3-2.5-2.1-5.5-3.1-9-2.3z"/><path d="M12 7.6v13M6 8.9c1.4 0 2.4.4 3.5 1.1M6 12.5c1.4 0 2.4.4 3.5 1.1M15 9.8c1.1-.7 2.1-1 3.3-1.1"/>',
    library: '<path d="M3.5 4.5h4v15h-4zM9.5 4.5h4v15h-4zM15.4 5.4l3.8-.9 3.3 14.2-3.8.9z"/>',
    review: '<rect x="3" y="5" width="18" height="15" rx="2"/><path d="M3 9h18m-12 5 2 2 4-4"/>',
    tag: '<path d="M3 3h8l10 10-8 8L3 11z"/><circle cx="7.4" cy="7.4" r="1.2"/>',
    plus: '<path d="M12 5v14M5 12h14"/>', database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
    menu: '<path d="M3 6h18M3 12h18M3 18h18"/>', search: '<circle cx="10.4" cy="10.4" r="6.6"/><path d="m16 16 5 5"/>',
    right: '<path d="m9 5 7 7-7 7"/>', down: '<path d="m5 9 7 7 7-7"/>', left: '<path d="m15 5-7 7 7 7"/>',
    arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>', launch: '<path d="M14 3h7v7m0-7L10 14m0-10H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4"/>',
    image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.4"/><path d="m3 18 5-5 4 3 4-6 5 6"/>',
    layers: '<path d="m12 3 9 5-9 5-9-5zM3 12l9 5 9-5m-18 4 9 5 9-5"/>', sort: '<path d="M5 6h14M5 12h10M5 18h6"/>',
    xpost: '<path d="m4 3 12 18h4L8 3zM20 3l-7.5 8.5M4 21l6.7-7.5"/>', article: '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8M8 12h8M8 16h5"/>',
    video: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3z"/>', link: '<path d="m10 13 4-4m-5 1-2 2a3.5 3.5 0 0 0 5 5l2-2m-2-8 2-2a3.5 3.5 0 0 1 5 5l-2 2"/>',
    download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>', close: '<path d="m5 5 14 14m0-14L5 19"/>',
    check: '<path d="m4 12 5 5L20 6"/>', file: '<path d="M6 3h8l4 4v14H6zM14 3v5h4"/>',
};
const ic = name => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${shapes[name] || ""}</svg>`;
document.querySelectorAll("[data-icon]").forEach(node => { node.innerHTML = ic(node.dataset.icon); });
function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}
function canonicalTag(value) {
    // Match the storage adapter's Unicode whitespace and locale-independent casing.
    const collapsed = String(value ?? "").replace(/[\p{White_Space}\u001c-\u001f]+/gu, " ").replace(/^ | $/g, "");
    return collapsed.normalize("NFC").toLowerCase().toUpperCase().normalize("NFC");
}
const eq = (a, b) => canonicalTag(a) === canonicalTag(b);
const kindNames = { x_post: "X post", video: "Video", article: "Article", other: "Source" };
const kindIcons = { x_post: "xpost", video: "video", article: "article", other: "link" };
const effectiveTags = record => record.reviewed_tags || record.suggested_tags;
const itemById = id => state.items.find(item => item.id === id);
const formatDate = value => { const d = new Date(value); return Number.isNaN(+d) ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }); };
const plural = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;
function sourceLink(url) { try {
    const u = new URL(url);
    return ["http:", "https:"].includes(u.protocol) ? esc(u.href) : "";
}
catch {
    return "";
} }
function sourceBadge(record) {
    return `<span class="source-label">${ic(kindIcons[record.source.kind] || "link")}${esc(kindNames[record.source.kind] || "Source")}</span>`;
}
function status(record) {
    return record.reviewed_tags ? '<span class="status done">Reviewed</span>' : '<span class="status">Awaiting review</span>';
}
function fileUrl(record, index, download = false) {
    return `api/records/${encodeURIComponent(record.id)}/attachments/${index}?revision=${record.revision}${download ? "&download=1" : ""}`;
}
const recLink = (id, review = false) => `?${review ? "review" : "record"}=${encodeURIComponent(id)}`;
const btn = (action, text, css = "quiet", attrs = "") => `<button type="button" class="${css}" data-action="${action}" ${attrs}>${text}</button>`;
function empty(title, detail, action = "") {
    return `<div class="empty"><span class="empty-icon">${ic("library")}</span><h2>${esc(title)}</h2><p>${esc(detail)}</p>${action ? `<div class="actions">${action}</div>` : ""}</div>`;
}
function libraryCard(record, queued = false) {
    const attachments = record.attachments || [];
    const image = attachments.findIndex(a => a.kind === "image" && a.status === "available");
    const id = esc(record.id);
    return `<article class="source-card${image < 0 ? " no-preview" : ""}"><div class="card-body">
    <div class="meta">${sourceBadge(record)}<span class="separator"></span><time>${esc(formatDate(record.source.accessed_at))}</time></div>
    <h2 class="card-title"><a data-route href="${recLink(id)}">${esc(record.source.title)}</a></h2>
    <p class="card-summary">${esc(record.summary)}</p><div class="card-bottom">
    <a class="button" data-route href="${recLink(id, queued)}">${queued ? "Review labels" : "Open record"}</a>${status(record)}</div></div>
    ${image < 0 ? "" : `<button class="preview" data-action="image" data-id="${id}" data-index="${image}" aria-label="View ${esc(attachments[image].name)}"><img loading="lazy" src="${fileUrl(record, image)}" alt="${esc(attachments[image].name)}"><span class="thumb-count">${ic("layers")}${plural(attachments.length, "attachment")}</span></button>`}</article>`;
}
function sorted(items) {
    const query = state.search.trim().toLocaleLowerCase();
    const tagQuery = canonicalTag(state.search);
    const list = items.filter(record => !query ||
        levels.some(level => effectiveTags(record)[level].some(tag => canonicalTag(tag).includes(tagQuery))) ||
        [record.source.title, record.source.url, record.source.author, record.source.text, record.summary,
            ...record.attachments.map(attachment => attachment.name)].some(value => (value || "").toLocaleLowerCase().includes(query)));
    return list.sort((a, b) => {
        if (state.sort === "title")
            return a.source.title.localeCompare(b.source.title);
        if (state.sort === "weight")
            return (b.weight || 0) - (a.weight || 0) || Date.parse(b.source.accessed_at) - Date.parse(a.source.accessed_at);
        return Date.parse(b.source.accessed_at) - Date.parse(a.source.accessed_at);
    });
}
function sortControl() {
    return `<label class="sort">${ic("sort")}<select id="sort" aria-label="Sort sources">${[["recent", "Recent first"], ["title", "Title A–Z"], ["weight", "Belief weight"]].map(([v, n]) => `<option value="${v}" ${v === state.sort ? "selected" : ""}>${n}</option>`).join("")}</select></label>`;
}
function availableTags(level) {
    return (state.tagsByLevel[level] || []).filter(tag => tag.count > 0);
}
function tagLink(level, tag = "") {
    const query = new URLSearchParams({view: "tags", level});
    if (tag) query.set("tag", tag);
    return `?${query}`;
}
function browseChoices() {
    const global = state.level === "all";
    const query = canonicalTag(state.inventorySearch);
    const inventory = global ? state.allTags : availableTags(state.level);
    const matching = inventory.filter(tag => canonicalTag(tag.label).includes(query));
    const choices = matching.map(tag => {
        const active = eq(state.tag,tag.label);
        const subtitle = global ? `<small class="tag-levels">${tag.levels.map(levelName).join(" · ")}</small>` : "";
        return `<a class="tag-filter${active ? " selected" : ""}" data-route href="${esc(tagLink(state.level,tag.label))}" ${active ? 'aria-current="true"' : ""}><span>${esc(tag.label)}${subtitle}</span><small aria-label="${plural(tag.count,"source")}">${tag.count}</small></a>`;
    }).join("");
    const none = query ? "No matching tags." : "No saved tags yet.";
    return `<a class="tag-filter${!state.tag ? " selected" : ""}" href="${esc(tagLink(state.level))}" data-route ${state.tag ? "" : 'aria-current="true"'}><span>All sources</span><small>${state.items.length}</small></a>${choices || `<p class="catalog-empty">${none}</p>`}`;
}
function tagBrowseView() {
    const level = state.level;
    const records = sorted(state.items.filter(record => {
        if (!state.tag) return true;
        const tags = effectiveTags(record);
        const labels = level === "all" ? Object.values(tags).flat() : tags[level];
        return labels.some(label => eq(label,state.tag));
    }));
    const levelTabs = ["all",...levels].map(key => `<a class="tab${key === level ? " active" : ""}" data-route href="${esc(tagLink(key))}" ${key === level ? 'aria-current="page"' : ""}>${key==="all"?"All tags":levelName(key)}</a>`).join("");
    main.innerHTML = `<div class="page-heading"><div><h1>Browse tags</h1><p>${plural(state.allTags.length,"saved tag")} across five levels.</p></div></div>
        <nav class="tabs level-tabs" aria-label="Tag levels">${levelTabs}</nav>
        <div class="catalog-layout"><div class="panel catalog-panel"><label class="search-wrap inventory-search">${ic("search")}<input type="search" id="tag-inventory-search" aria-label="Search saved tags" placeholder="Search tags" value="${esc(state.inventorySearch)}"></label><nav id="inventory-choices" aria-label="${level==="all"?"All tags":levelName(level)+" tags"}">${browseChoices()}</nav></div>
        <section><div class="section-head"><h2>${esc(state.tag || "All sources")}</h2><span class="mini-count">${plural(records.length,"source")}</span></div>
        <div class="cards">${records.map(r=>libraryCard(r)).join("") || empty("No matching sources", state.tag ? "Choose another tag or clear the search." : "Add a source or clear the search.")}</div></section></div>`;
}
function domainSection() {
    const populated = availableTags("domain");
    if (!populated.length) return "";
    return `<section class="section"><div class="section-head"><h2>Browse by domain</h2><a class="text-button" data-route href="?view=tags">View all tags</a></div>
        <div class="domain-list">${populated.map(({label,count}) => `<a class="domain-card" data-route href="${esc(tagLink("domain",label))}"><span class="domain-icon">${ic("tag")}</span><span class="domain-name"><strong>${esc(label)}</strong></span><span class="mini-count">${plural(count,"source")}</span></a>`).join("")}</div></section>`;
}
function recordFacets(record) {
    const tags = effectiveTags(record);
    return `<section class="panel"><h2>Tags</h2><dl class="record-facets">${levels.map(level => `<div><dt>${levelName(level)}</dt><dd>${tags[level].map(label => `<a class="record-tag" data-route href="${esc(tagLink(level,label))}">${esc(label)}</a>`).join("")}</dd></div>`).join("")}</dl></section>`;
}
function browseLocation(q) {
    state.level = levels.includes(q.get("level")) ? q.get("level") : "all";
    state.tag = q.get("tag") || "";
    if (q.get("view") !== "tree") return;
    // Old bookmarks encoded one label per level. Open the most specific selection.
    try {
        const old = JSON.parse(q.get("path") || "[]");
        if (Array.isArray(old) && old.length && old.length <= levels.length && old.every(label => typeof label === "string")) {
            state.level = levels[old.length - 1];
            state.tag = old[old.length - 1];
        }
    } catch {}
    history.replaceState(null, "", tagLink(state.level,state.tag));
}
function listView(queue) {
    const all = queue ? state.items.filter(i => !i.reviewed_tags) : state.items;
    const filtered = queue || state.filter === "all" ? all : all.filter(r => Boolean(r.reviewed_tags) === (state.filter === "reviewed"));
    const items = sorted(filtered);
    const filters = [["all", "All sources"], ["pending", "Awaiting review"], ["reviewed", "Reviewed"]];
    main.innerHTML = `<div class="page-heading"><div><h1>${queue ? "Review queue" : "Source library"}</h1><p>${queue ? `${plural(all.length, "source")} awaiting label review` : `${plural(all.length, "saved source")} in your library`}</p></div></div>
    <div class="toolbar">${queue ? "<h2>Pending sources</h2>" : `<div class="tabs" aria-label="Review status">${filters.map(([v, n]) => btn("filter", n, "tab", `aria-pressed="${state.filter === v}" data-filter="${v}"`)).join("")}</div>`}${sortControl()}</div>
    <div class="cards">${items.map(r => libraryCard(r, queue)).join("") || (all.length ? empty("No matching sources", "Try another search or review status.", btn("reset-filter", "Clear filters")) : queue ? empty("Queue is clear", "New sources appear here until you review their labels.") : empty("Your library is empty", "Add your first link to start collecting sources.", btn("capture", `${ic("plus")} Add source`, "button")))}</div>
    ${!queue && !state.search && state.filter === "all" ? domainSection() : ""}`;
}
function reader(record) {
    const id = esc(record.id);
    const source = record.source;
    const src = sourceLink(source.url);
    const attachments = record.attachments.map((a, i) => `<figure class="attachment">
    ${a.kind === "image" && a.status === "available" ? `<button class="attachment-preview" data-action="image" data-id="${id}" data-index="${i}" aria-label="Enlarge ${esc(a.name)}"><img loading="lazy" src="${fileUrl(record, i)}" alt="${esc(a.name)}"></button>` : ""}
    <figcaption><strong>${esc(a.name)}</strong>${a.note ? `<p>${esc(a.note)}</p>` : ""}<div class="attachment-actions">${a.status === "available" ? `<a class="text-button" href="${fileUrl(record, i, true)}" download>${ic("download")} Download</a>` : `<span class="status">Unavailable</span>`} ${sourceLink(a.url) ? `<a class="text-button" href="${sourceLink(a.url)}" target="_blank" rel="noopener noreferrer">Original ${ic("launch")}</a>` : ""}</div></figcaption></figure>`).join("");
    const textName = source.acquisition === "transcript" ? "Transcript" : "Source text";
    main.innerHTML = `<article><div class="reader-heading"><div class="meta">${sourceBadge(record)}<span class="separator"></span>${status(record)}</div><h1>${esc(source.title)}</h1><div class="meta">${source.author ? `<span>${esc(source.author)}</span><span class="separator"></span>` : ""}<span>Saved ${esc(formatDate(source.accessed_at))}</span></div>
   <div class="actions"><a class="button" data-route href="${recLink(id, true)}">${ic("review")}${record.reviewed_tags ? "Edit review" : "Review labels"}</a>${src ? `<a class="quiet" href="${src}" rel="noopener noreferrer" target="_blank">Open original ${ic("launch")}</a>` : ""}</div></div>
   <div class="reader-layout"><div><section class="panel"><h2>Summary</h2><p>${esc(record.summary)}</p>
   <details><summary>${textName}${source.coverage === "partial" ? " · Partial coverage" : ""}</summary><p class="evidence">${esc(source.text)}</p></details>
   ${source.limitations?.length ? `<details><summary>Source notes (${source.limitations.length})</summary><ul>${source.limitations.map(l => `<li>${esc(l)}</li>`).join("")}</ul></details>` : ""}</section>
   ${attachments ? `<section class="panel"><h2>Attachments <span class="mini-count">(${record.attachments.length})</span></h2><div class="attachments">${attachments}</div></section>` : ""}</div>
   <aside>${recordFacets(record)}
   <section class="panel"><h2>Belief weight</h2><p>${esc(weightLabel(record.weight))}</p>${record.weight_reason ? `<p>${esc(record.weight_reason)}</p>` : ""}</section></aside></div></article>`;
}
function weightLabel(w) {
    return w == null ? "Unrated" : ({ "-2": "−2 · Strongly doubt", "-1": "−1 · Lean toward doubt", "0": "0 · Undecided", "1": "+1 · Lean toward belief", "2": "+2 · Strongly believe" })[w];
}
function syncLayout() {
    const queue = state.items.filter(r => !r.reviewed_tags).length;
    el("library-count").textContent = state.items.length;
    el("queue-count").textContent = queue;
    const current = state.view === "record" ? "library" : state.view;
    document.querySelectorAll("[data-nav]").forEach(a => { if (a.dataset.nav === current)
        a.setAttribute("aria-current", "page");
    else
        a.removeAttribute("aria-current"); });
    const label = ({ library: "Library", record: "Record", queue: "Review queue", tags: "Browse tags" })[state.view] || "Library";
    el("breadcrumb").innerHTML = `Workspace ${ic("right")} ${state.view === "record" ? `<a class="text-button" data-route href="./">Library</a> ${ic("right")}` : ""}<strong>${label}</strong>`;
    document.title = `${label} · Information Hub · Cohilo`;
}
function render() {
    syncLayout();
    if (state.view === "tags")
        tagBrowseView();
    else if (state.view === "record") {
        const rec = itemById(state.currentId);
        if (rec)
            reader(rec);
        else
            main.innerHTML = empty("Record unavailable", "This item could not be found in the current library.", '<a class="quiet" data-route href="./">Back to library</a>');
    }
    else
        listView(state.view === "queue");
}
async function api(url, opts = {}) {
    const res = await fetch(url, { ...opts, headers: { Accept: "application/json", ...(opts.body ? { "Content-Type": "application/json" } : {}) } });
    const result = await res.json().catch(() => ({ error: "The server returned an unreadable response." }));
    if (!res.ok || result.error)
        throw new Error(result.error || `Request failed (${res.status})`);
    return result;
}
async function load() {
    state.loadGeneration = (state.loadGeneration || 0) + 1;
    const data = await api("api/library");
    state.items = data.items;
    state.tagsByLevel = data.taxonomy.tags_by_level;
    state.allTags = data.taxonomy.all_tags;
    state.loaded = true;
    main.setAttribute("aria-busy", "false");
}
function route() {
    if (dlg.open)
        dlg.close();
    state.review = null;
    const q = new URLSearchParams(location.search);
    state.currentId = q.get("review") || q.get("record");
    const view = q.get("view");
    state.view = state.currentId ? "record" : view === "queue" ? "queue" : (view === "tags" || view === "tree") ? "tags" : "library";
    if (state.view === "tags") browseLocation(q);
    render();
    if (q.has("review") && itemById(state.currentId))
        startReview(itemById(state.currentId));
}
function go(url, replace = false) {
    if (replace)
        history.replaceState(null, "", url);
    else
        history.pushState(null, "", url);
    mobileMenu(false);
    route();
    window.scrollTo({ top: 0, behavior: "auto" });
}
function mobileMenu(open) {
    el("sidebar").inert = window.matchMedia("(max-width:1024px)").matches && !open;
    document.body.classList.toggle("nav-open", open);
    el("scrim").hidden = !open;
    el("menu-toggle").setAttribute("aria-expanded", String(open));
}
function toast(message) { clearTimeout(toast.timer); el("notice").textContent = message; el("notice").hidden = false; toast.timer = setTimeout(() => el("notice").hidden = true, 3500); }
function modal(title, content, footer = "", variant = "") {
    dlg.className = variant;
    el("dialog-content").innerHTML = `<div class="dialog-heading"><h2 id="dialog-title">${title}</h2>${btn("close", ic("close"), "icon-btn", 'aria-label="Close dialog"')}</div>${content}${footer ? `<div class="dialog-footer">${footer}</div>` : ""}`;
    if (!dlg.open) {
        dlg.showModal();
        document.body.classList.add("modal-open");
    }
}
function closeModal() {
    if (dlg.dataset.busy === "true")
        return;
    if (state.review && new URLSearchParams(location.search).has("review"))
        go(recLink(state.review.id), true);
    else {
        dlg.close();
        state.review = null;
    }
}
function imageViewer(record, index) {
    const a = record?.attachments[index];
    if (!a || a.status !== "available" || a.kind !== "image")
        return;
    modal("Attachment", `<div class="dialog-body"><img class="light-image" src="${fileUrl(record, index)}" alt="${esc(a.name)}"><strong>${esc(a.name)}</strong>${a.note ? `<p class="context">${esc(a.note)}</p>` : ""}</div>`, `<a class="quiet" href="${fileUrl(record, index, true)}" download>${ic("download")}Download image</a>${btn("close", "Done", "button")}`, "lightbox");
}
function captureDialog() {
    modal("Add source", `<form id="capture-form" class="dialog-body">
    <label class="form-field">Source link<input id="capture-url" name="url" type="url" placeholder="https://…" required autofocus></label>
    <label class="form-field">Source text or transcript <em>Optional for accessible links</em><textarea id="capture-text" rows="3" placeholder="Paste the post, article, or transcript"></textarea></label>
    <details class="capture-details"><summary>Title and summary</summary><div class="form-stack"><label class="form-field">Title <em>Optional</em><input id="capture-title" type="text"></label><label class="form-field">Summary <em>Optional · defaults to selected source sentences</em><textarea id="capture-summary" rows="3"></textarea></label></div></details>
    <label class="form-field">Attachments <em>Optional · images and files</em><input id="capture-files" type="file" multiple></label><div class="error-message" id="form-error" role="alert" hidden></div></form>`, `${btn("close", "Cancel", "text-button")}<button type="submit" class="button" form="capture-form">${ic("plus")} Save source</button>`);
    el("capture-url").focus();
}
function modalBusy(on) {
    dlg.dataset.busy = String(on);
    dlg.querySelectorAll("button, input, select, textarea").forEach(control => {
        if (on) {
            control.dataset.wasDisabled = String(control.disabled);
            control.disabled = true;
        }
        else if (control.dataset.wasDisabled !== undefined) {
            control.disabled = control.dataset.wasDisabled === "true";
            delete control.dataset.wasDisabled;
        }
    });
}
function formError(message) { const target = el("form-error"); if (target) {
    target.textContent = message;
    target.hidden = false;
} }
function filePayload(file) {
    return new Promise((resolve, reject) => { const r = new FileReader(); r.onerror = () => reject(new Error(`Could not read ${file.name}`)); r.onload = () => resolve({ name: file.name, content_base64: r.result.split(",")[1] }); r.readAsDataURL(file); });
}
async function saveCapture(event) {
    event.preventDefault();
    if (dlg.dataset.busy === "true")
        return;
    const request = { url: el("capture-url").value.trim() };
    for (const key of ["text", "title", "summary"]) {
        const value = el(`capture-${key}`).value.trim();
        if (value)
            request[key] = value;
    }
    const files = Array.from(el("capture-files").files);
    const encodedBytes = files.reduce((sum, file) => sum + 4 * Math.ceil(file.size / 3), 0);
    if (encodedBytes + new Blob([JSON.stringify(request)]).size > 32 * 1024 * 1024) {
        formError("These attachments exceed the 32 MiB request limit. Choose smaller files or add them in chat.");
        return;
    }
    modalBusy(true);
    try {
        if (files.length)
            request.files = await Promise.all(files.map(filePayload));
        const item = await api("api/capture", { method: "POST", body: JSON.stringify(request) });
        await load();
        modalBusy(false);
        go(recLink(item.id));
        toast("Source saved.");
    }
    catch (e) {
        modalBusy(false);
        formError(e.message + (request.text ? "" : " You can paste the source text above or save the link in chat."));
    }
}
function startReview(record) {
    const original = effectiveTags(record);
    state.review = {
        id: record.id, revision: record.revision, original, suggested: record.suggested_tags,
        tags: Object.fromEntries(levels.map(level => [level,[...original[level]]])),
        drafts: {}, editing: {}, composing: new Set(), weight: record.weight, reason: record.weight_reason || "",
    };
    reviewDialog();
}
function tagPills(level) {
    const w = state.review;
    return w.tags[level].map((label,index) => {
        const editing = w.editing[level] === index;
        const attrs = `data-level="${level}" data-index="${index}"`;
        const name = `${esc(label)} in ${levelName(level)}`;
        return `<span class="tag-pill${editing ? " editing" : ""}">${btn("edit-tag",esc(label),"pill-label",`${attrs} aria-label="Edit ${name}" aria-pressed="${editing}"`)}${btn("remove-tag",ic("close"),"pill-remove",`${attrs} aria-label="Remove ${name}"`)}</span>`;
    }).join("");
}
function reviewField(level) {
    const w = state.review;
    const editing = w.editing[level] != null;
    return `<div class="level-row" id="level-${level}">
        <label class="level-name" for="tag-${level}">${levelName(level)}</label>
        <div class="level-controls"><div class="chip-box"><div class="level-pills" id="pills-${level}">${tagPills(level)}</div>
        <div class="tag-entry"><input data-tag-input="${level}" id="tag-${level}" role="combobox" aria-autocomplete="list" aria-controls="choices-${level}" aria-expanded="false" aria-describedby="tag-help tag-error-${level}" value="${esc(w.drafts[level] || "")}" autocomplete="off">
        ${btn("commit-tag",ic(editing ? "check":"plus"),"tag-commit",`data-level="${level}" aria-label="${editing ? "Apply edit to" : "Add tag to"} ${levelName(level)}"`)}</div></div>
        <div class="tag-typeahead" role="listbox" aria-label="Saved tag suggestions for ${levelName(level)}" id="choices-${level}" hidden></div>
        <span class="tag-message" id="tag-error-${level}" role="status"></span></div></div>`;
}
function reviewDialog() {
    const w = state.review, rec = itemById(w.id);
    if (!rec) return;
    const weights = ["",-2,-1,0,1,2];
    modal("Review labels", `<form id="review-form" class="dialog-body">
        <div><p class="context">${esc(rec.source.title)}</p><details class="review-summary"><summary>Read summary</summary><p>${esc(rec.summary)}</p></details></div>
        <p class="review-instructions" id="tag-help">Type a tag and press Enter to add it in ALL CAPS. Use the arrow keys to choose a saved tag, or select a pill to edit it.</p>
        <div class="level-editor">${levels.map(reviewField).join("")}</div>
        <section class="belief-fields"><label class="form-field">Belief weight <em>Your assessment of the main claim · optional</em><select id="review-weight">${weights.map(val => `<option value="${val}" ${(w.weight == null ? "" : w.weight) === val ? "selected" : ""}>${weightLabel(val === "" ? null : val)}</option>`).join("")}</select></label>
        <label class="form-field">Reason <em>Optional</em><textarea id="review-reason" rows="2" ${w.weight === null ? "disabled" : ""} placeholder="Why this weight?">${esc(w.reason)}</textarea></label></section>
        <div class="error-message" id="form-error" role="alert" hidden></div></form>`,
        `${btn("close","Skip review","text-button")}${btn("save-review",`${ic("check")}Save review`,"button",'id="save-review"')}`, "review-modal");
}
function refreshLevel(level, message="", focus=true) {
    const w = state.review;
    const input = el(`tag-${level}`);
    const editing = w.editing[level] != null;
    el(`pills-${level}`).innerHTML = tagPills(level);
    input.value = w.drafts[level] || "";
    const commit = el(`level-${level}`).querySelector('[data-action="commit-tag"]');
    commit.innerHTML = ic(editing ? "check":"plus");
    commit.setAttribute("aria-label", `${editing ? "Apply edit to" : "Add tag to"} ${levelName(level)}`);
    el(`tag-error-${level}`).textContent = message;
    if (focus) input.focus({preventScroll:true});
    closeSuggestions();
}
function finishTag(level,focus=true) {
    const w = state.review, input = el(`tag-${level}`);
    if (w.composing.has(level)) return false;
    const label = canonicalTag(input.value);
    const index = w.editing[level];
    if (!label && index == null) return true;
    if (!label) {
        el(`tag-error-${level}`).textContent = "Enter a replacement or press Escape to cancel this edit.";
        input.focus();
        return false;
    }
    const duplicate = w.tags[level].some((tag,i) => i !== index && eq(tag,label));
    if (duplicate && index != null) {
        el(`tag-error-${level}`).textContent = "That tag already exists at this level.";
        input.focus();
        return false;
    }
    if (index != null) w.tags[level][index] = label;
    else if (!duplicate) w.tags[level].push(label);
    delete w.drafts[level];
    delete w.editing[level];
    refreshLevel(level,duplicate ? "That tag is already here." : "",focus);
    return true;
}
function editTag(level,index) {
    const w = state.review;
    if (w.editing[level] === index) {
        el(`tag-${level}`).focus();
        return;
    }
    if (!finishTag(level,false)) return;
    w.editing[level] = index;
    w.drafts[level] = w.tags[level][index];
    refreshLevel(level);
    el(`tag-${level}`).select();
}
function removeTag(level,index) {
    const w = state.review;
    w.tags[level].splice(index,1);
    if (w.editing[level] === index) {
        delete w.editing[level];
        delete w.drafts[level];
    } else if (w.editing[level] > index) w.editing[level]--;
    refreshLevel(level);
}
function rankedSuggestions(level,text) {
    const term = canonicalTag(text);
    return state.allTags.map(tag => {
        const name = canonicalTag(tag.label);
        return {tag, name, sameLevel:tag.levels.includes(level), prefix:name.startsWith(term)};
    }).filter(match => match.name.includes(term)).sort((a,b) =>
        Number(b.sameLevel) - Number(a.sameLevel) || Number(b.prefix) - Number(a.prefix)
        || a.tag.label.localeCompare(b.tag.label)
    ).map(match => match.tag);
}
function closeSuggestions() {
    const w = state.review;
    if (!w?.menu) return;
    const input = el(`tag-${w.menu.level}`), list = el(`choices-${w.menu.level}`);
    if (input && list) {
        list.hidden = true;
        list.replaceChildren();
        input.setAttribute("aria-expanded","false");
        input.removeAttribute("aria-activedescendant");
    }
    w.menu = null;
}
function showSuggestions(level, allowEmpty = false) {
    const w = state.review;
    if (!w || w.composing.has(level)) return;
    closeSuggestions();
    const input = el(`tag-${level}`), list = el(`choices-${level}`);
    if (!allowEmpty && !canonicalTag(input.value)) return;
    const all = rankedSuggestions(level,input.value);
    if (!all.length) return;
    const matches = all.slice(0, 24);
    // Preserve an exact cross-level match even in a long list of partial matches.
    const exact = all.find(tag => eq(tag.label,input.value));
    if (exact && !matches.includes(exact)) matches[matches.length - 1] = exact;
    w.menu = {level, matches, index:-1};
    const more = all.length > matches.length
        ? `<p role="presentation" class="catalog-empty">Showing ${matches.length} of ${all.length} tags. Type more to narrow the list.</p>` : "";
    list.innerHTML = matches.map((tag,index) => `<div class="suggest-option" role="option" aria-selected="false" id="choice-${level}-${index}" data-action="suggest-tag" data-index="${index}" data-level="${level}"><strong>${esc(tag.label)}</strong><small>${esc(tag.levels.map(levelName).join(" · "))}</small></div>`).join("") + more;
    list.hidden = false;
    input.setAttribute("aria-expanded","true");
}
function moveSuggestion(level,direction) {
    if (state.review.menu?.level !== level) showSuggestions(level, true);
    const menu = state.review.menu;
    if (!menu) return;
    if (menu.index >= 0) el(`choice-${level}-${menu.index}`).setAttribute("aria-selected","false");
    const index = menu.index === -1 ? (direction>0 ? 0 : menu.matches.length-1) : (menu.index+direction+menu.matches.length)%menu.matches.length;
    menu.index = index;
    const choice = el(`choice-${level}-${index}`);
    choice.setAttribute("aria-selected","true");
    el(`tag-${level}`).setAttribute("aria-activedescendant",choice.id);
    choice.scrollIntoView({block:"nearest"});
}
function chooseSuggestion(level,index) {
    const menu = state.review?.menu;
    const tag = menu?.level === level ? menu.matches[index] : null;
    if (!tag) return;
    el(`tag-${level}`).value = tag.label;
    state.review.drafts[level] = tag.label;
    closeSuggestions();
    finishTag(level);
}
function tagKey(event) {
    const level = event.target.dataset.tagInput;
    const w = state.review;
    if (!level || !w || event.isComposing || event.keyCode === 229 || w.composing.has(level)) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        moveSuggestion(level, event.key === "ArrowDown" ? 1 : -1);
    } else if (event.key === "Enter") {
        event.preventDefault();
        if (w.menu?.level === level && w.menu.index >= 0) chooseSuggestion(level,w.menu.index);
        else { closeSuggestions(); finishTag(level); }
    } else if (event.key === "Escape" && (w.editing[level] != null || w.menu || event.target.value)) {
        event.preventDefault();
        event.stopPropagation();
        const dismissOnly = w.menu && w.editing[level] == null;
        closeSuggestions();
        if (dismissOnly) return;
        delete w.editing[level];
        delete w.drafts[level];
        refreshLevel(level);
    }
}
async function saveReview() {
    const w = state.review;
    if (!w || dlg.dataset.busy === "true" || w.composing.size) return;
    const rec = itemById(w.id);
    for (const level of levels) {
        if (!finishTag(level,false)) return;
        if (!w.tags[level].length) {
            el(`tag-error-${level}`).textContent = `Add at least one ${level} tag.`;
            el(`tag-${level}`).focus();
            return;
        }
    }
    const reason = w.weight === null ? null : w.reason.trim() || null;
    const matches = other => levels.every(level => w.tags[level].length === other[level].length && w.tags[level].every((label,i)=>label===other[level][i]));
    if (rec.reviewed_tags && matches(w.original) && rec.weight === w.weight && (rec.weight_reason || null) === reason) {
        closeModal();
        toast("Review already up to date.");
        return;
    }
    const request = {id:w.id, expected_revision:w.revision, tags:matches(w.suggested) ? "accept" : w.tags};
    if (w.weight !== rec.weight || reason !== (rec.weight_reason || null)) {
        request.weight = w.weight;
        request.reason = reason;
    }
    modalBusy(true);
    try {
        await api("api/review",{method:"POST",body:JSON.stringify(request)});
        await load(); modalBusy(false); go(recLink(w.id),true); toast("Review saved.");
    } catch (error) {
        modalBusy(false); formError(error.message);
        if (/revision|another writer|changed this item|conflict/i.test(error.message)) {
            el("form-error").insertAdjacentHTML("beforeend",`<div>${btn("reload","Reload current review","text-button")}</div>`);
        }
    }
}
async function refreshVisible() {
    if (!state.loaded || dlg.open || document.visibilityState !== "visible" || state.refreshing)
        return;
    state.refreshing = true;
    const generation = state.loadGeneration;
    try {
        const data = await api("api/library");
        if (!dlg.open && generation === state.loadGeneration) {
            state.items = data.items;
            state.tagsByLevel = data.taxonomy.tags_by_level;
            state.allTags = data.taxonomy.all_tags;
            render();
        }
    }
    catch (e) {
        toast(`Refresh failed. ${e.message}`);
    }
    finally {
        state.refreshing = false;
    }
}
function start() {
    mobileMenu(false);
    window.matchMedia("(max-width:1024px)").addEventListener("change", () => mobileMenu(false));
    window.addEventListener("focus", refreshVisible);
    document.addEventListener("visibilitychange", refreshVisible);
    window.addEventListener("popstate", () => { if (state.loaded)
        route(); });
    el("menu-toggle").addEventListener("click", () => mobileMenu(!document.body.classList.contains("nav-open")));
    el("scrim").addEventListener("click", () => mobileMenu(false));
    el("add-source").addEventListener("click", () => { mobileMenu(false); captureDialog(); });
    el("search").addEventListener("input", e => {
        state.search = e.target.value;
        if (state.view === "record")
            go("./");
        else
            render();
    });
    dlg.addEventListener("close", () => { if (!dlg.open)
        document.body.classList.remove("modal-open"); });
    dlg.addEventListener("cancel", e => { e.preventDefault(); closeModal(); });
    document.addEventListener("focusin", e => {
        if (e.target.dataset.tagInput && state.review) showSuggestions(e.target.dataset.tagInput);
        else if (!e.target.closest(".tag-typeahead")) closeSuggestions();
    });
    document.addEventListener("mousedown", e => {
        // Retain keyboard focus in the combobox while a pointer selects an option.
        if (e.target.closest("[data-action='suggest-tag']")) e.preventDefault();
    });
    document.addEventListener("compositionstart", e => {
        closeSuggestions();
        if (e.target.dataset.tagInput && state.review) state.review.composing.add(e.target.dataset.tagInput);
    });
    document.addEventListener("compositionend", e => {
        if (e.target.dataset.tagInput && state.review) {
            state.review.composing.delete(e.target.dataset.tagInput);
            showSuggestions(e.target.dataset.tagInput);
        }
    });
    document.addEventListener("keydown", tagKey);
    document.addEventListener("keydown", e => {
        if (e.key === "/" && !dlg.open && !["input", "textarea", "select"].includes(document.activeElement?.tagName.toLowerCase())) {
            e.preventDefault();
            el("search").focus();
        }
        if (e.key === "Escape" && !dlg.open)
            mobileMenu(false);
    });
    document.addEventListener("input", e => {
        if (e.target.id === "tag-inventory-search") {
            state.inventorySearch = e.target.value;
            el("inventory-choices").innerHTML = browseChoices();
        }
        if (e.target.dataset.tagInput && state.review) {
            state.review.drafts[e.target.dataset.tagInput] = e.target.value;
            el("tag-error-" + e.target.dataset.tagInput).textContent = "";
            showSuggestions(e.target.dataset.tagInput);
        }
        if (e.target.id === "review-reason")
            state.review.reason = e.target.value;
    });
    document.addEventListener("change", e => {
        if (e.target.id === "sort") {
            state.sort = e.target.value;
            render();
        }
        if (e.target.id === "review-weight") {
            const w = state.review;
            w.weight = e.target.value === "" ? null : Number(e.target.value);
            if (w.weight === null)
                w.reason = "";
            el("review-reason").disabled = w.weight === null;
            el("review-reason").value = w.reason;
        }
    });
    document.addEventListener("submit", e => { if (e.target.id === "capture-form")
        saveCapture(e);
    else if (e.target.id === "review-form")
        e.preventDefault(); });
    document.addEventListener("click", click);
    initialize();
}
function click(e) {
    if (!e.target.closest(".level-controls")) closeSuggestions();
    const a = e.target.closest("a[data-route],a[data-nav]");
    if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
        e.preventDefault();
        if (a.dataset.nav) {
            state.search = "";
            state.inventorySearch = "";
            state.filter = "all";
            el("search").value = "";
        }
        if (state.view !== "tags") state.inventorySearch = "";
        go(a.href);
        if (!dlg.open)
            main.focus({ preventScroll: true });
        return;
    }
    const b = e.target.closest("[data-action]");
    if (!b || b.disabled)
        return;
    const action = b.dataset.action;
    if (action === "close")
        closeModal();
    else if (action === "capture")
        captureDialog();
    else if (action === "image")
        imageViewer(itemById(b.dataset.id), Number(b.dataset.index));
    else if (action === "filter") {
        state.filter = b.dataset.filter;
        render();
    }
    else if (action === "reset-filter") {
        state.search = "";
        state.filter = "all";
        el("search").value = "";
        render();
    }
    else if (action === "suggest-tag") chooseSuggestion(b.dataset.level, Number(b.dataset.index));
    else if (action === "edit-tag") editTag(b.dataset.level, Number(b.dataset.index));
    else if (action === "remove-tag") removeTag(b.dataset.level, Number(b.dataset.index));
    else if (action === "commit-tag") finishTag(b.dataset.level);
    else if (action === "save-review") saveReview();
    else if (action === "reload")
        initialize();
}
async function initialize() {
    try {
        await load();
        route();
    }
    catch (e) {
        if (dlg.open)
            dlg.close();
        main.setAttribute("aria-busy", "false");
        main.innerHTML = empty("Could not load the library", e.message, btn("reload", "Try again"));
    }
}
start();
