'use strict';

const el = (name, cls, value) => {
  const node = document.createElement(name);
  if (cls) node.className = cls;
  if (value !== undefined && value !== null) node.textContent = String(value);
  return node;
};
const $ = id => document.getElementById(id);
const svgNS = 'http://www.w3.org/2000/svg';
function icon(name) {
  const svg = document.createElementNS(svgNS, 'svg');
  svg.setAttribute('class', 'icon');
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(svgNS, 'use');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}
function linkedText(node, name, label) {
  node.append(icon(name), document.createTextNode(label));
  return node;
}
const tabs = {stages: ['Stages', 'list'], overview: ['Overview', 'grid'], evidence: ['Evidence', 'file'], chat: ['Research chat', 'chat']};
const kindNames = {forecast: 'Forecast check', valuation: 'Estimation', readiness: 'Readiness check', request: 'Estimation'};
const kindIcons = {forecast: 'bars', valuation: 'book', readiness: 'list', request: 'file'};
const statusNames = {partial: 'Partial coverage', failed: 'Readiness failed', archived: 'Archived', complete: 'Complete', pending: 'Pending', in_review:'In review', submitted: 'Submitted', queued: 'Queued'};
const state = {records: [], chatAvailable: false, dispatchAvailable: false, dispatchMode: 'manual', selected: '', tab: 'overview'};
const chatDrafts = new Map();
const chatPending = new Set();
const chatErrors = new Map();
const chatModes = new Map();
const messagesByRecord = new Map();
const chatVersions = new Map();
const stageWorkflows = new Map();
const stageDrafts = new Map();
let refreshRunning = false;
let loaded = false;

async function api(url, data) {
  const options = data ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)} : {};
  if (url.startsWith('api/stages') || url.startsWith('api/jobs/')) options.signal = AbortSignal.timeout(45000);
  const res = await fetch(url, {...options, cache: 'no-store'});
  let body;
  try { body = await res.json(); } catch { throw new Error('The app returned an unreadable response.'); }
  if (!res.ok) {
    const error = new Error(typeof body.error === 'string' ? body.error : (body.message || 'The app could not complete that request.'));
    error.status = res.status;
    throw error;
  }
  return body;
}
const fmtDate = value => {
  if (!value) return 'Date unavailable';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('en-GB', {day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(date);
};
function historyDate(item, showTime) {
  const label = fmtDate(item.date);
  if (!showTime) return label;
  const date = new Date(item.date);
  if (Number.isNaN(date.getTime())) return label;
  return label + ' · ' + date.toISOString().slice(11,19) + ' UTC';
}
const humanize = value => String(value || '').replaceAll('_',' ').replace(/^./, first => first.toUpperCase());
const selected = () => state.records.find(item => item.id === state.selected);
const hashFor = (id, tab = 'overview') => '#' + new URLSearchParams({run:id, view:tab}).toString();
const say = value => { $('notice').textContent = value; };
function openDialog() {
  $('ticker').value = '';
  $('request-error').hidden = true;
  $('request-dialog').showModal();
  $('ticker').focus();
}
function closeMenu(restoreFocus = false) {
  const wasOpen = document.body.classList.contains('menu-open');
  document.body.classList.remove('menu-open');
  $('shade').hidden = true;
  $('open-menu').setAttribute('aria-expanded', 'false');
  if (restoreFocus && wasOpen) $('open-menu').focus();
}
const historyOpenTickers = new Map();
const historyOpenRuns = new Map();
let historyLastSelection = '';
let historyRenderKey = '';
function historyRunStatus(item) {
  const entry = stageWorkflows.get(item.id);
  const workflow = entry?.snapshot;
  const progress = workflow ? {
    approved: workflow.stages.filter(stage => stage.review.approved).length,
    total: workflow.stages.length
  } : item.stageProgress;
  const running = entry?.activeStage || workflow?.stages.some(stage => pendingJob(stage));
  if (running) return 'Stage in progress';
  const label = statusNames[item.status] || humanize(item.status);
  return progress ? label + ' · ' + progress.approved + '/' + progress.total + ' approved' : label;
}
function historyRunLink(item, estimation = false) {
  const link = el('a','run-link history-run-link');
  link.href = hashFor(item.id,estimation ? 'stages' : 'overview');
  if (item.id === state.selected) {
    link.classList.add('active');
    link.setAttribute('aria-current','page');
  }
  const badge = el('span','run-icon');
  badge.append(icon(kindIcons[item.kind] || 'file'));
  const text = el('span','run-text');
  text.append(
    el('strong','',item.kind === 'request' ? 'Estimation' : (kindNames[item.kind] || item.title || 'Research')),
    el('small','history-run-date',historyDate(item,true)),
    el('span','history-run-status',historyRunStatus(item))
  );
  link.append(badge,text);
  link.title = (item.title || kindNames[item.kind] || 'Research') + '\n' + item.run_id;
  link.addEventListener('click', () => {
    historyOpenRuns.set(item.id,true);
    closeMenu();
  });
  return link;
}
function historyEstimation(item) {
  const active = item.id === state.selected;
  const group = el('section','history-estimation' + (active ? ' is-current' : ''));
  const heading = el('div','history-estimation-heading');
  const views = el('nav','history-run-views');
  views.id = 'history-views-' + item.id;
  views.setAttribute('aria-label',item.ticker + ' estimation from ' + historyDate(item,true));
  const toggle = el('button','history-run-toggle');
  toggle.type = 'button';
  toggle.append(icon('chevron'));
  toggle.setAttribute('aria-controls',views.id);
  const open = historyOpenRuns.get(item.id) ?? active;
  const setOpen = value => {
    views.hidden = !value;
    toggle.setAttribute('aria-expanded',String(value));
    toggle.setAttribute('aria-label',(value ? 'Collapse' : 'Expand') + ' estimation from ' + historyDate(item,true));
  };
  setOpen(open);
  toggle.addEventListener('click', () => {
    const value = views.hidden;
    historyOpenRuns.set(item.id,value);
    setOpen(value);
  });
  for (const [key,[title,glyph]] of Object.entries(tabs)) {
    const link = linkedText(el('a','history-view-link'),glyph,title);
    link.href = hashFor(item.id,key);
    if (active && state.tab === key) {
      link.classList.add('active');
      link.setAttribute('aria-current','page');
    }
    link.addEventListener('click', () => closeMenu());
    views.append(link);
  }
  heading.append(toggle,historyRunLink(item,true));
  group.append(heading,views);
  return group;
}
function historyList() {
  const node = $('history');
  const query = $('history-search').value.trim().toLowerCase();
  const renderKey = JSON.stringify([
    state.records.map(item => [item.id,item.ticker,item.company,item.title,item.kind,item.status,item.run_id,item.date,historyRunStatus(item)]),
    state.selected,state.tab,query,[...historyOpenTickers],[...historyOpenRuns]
  ]);
  if (historyRenderKey === renderKey) return;
  historyRenderKey = renderKey;
  node.replaceChildren();
  $('record-count').textContent = String(state.records.length);
  $('record-count').setAttribute('aria-label',state.records.length + ' saved research records');
  const filtered = state.records.filter(item => [item.ticker,item.company,item.title,item.kind,item.status,item.run_id,item.id,fmtDate(item.date)].join(' ').toLowerCase().includes(query));
  const byTicker = new Map();
  for (const item of filtered) {
    if (!byTicker.has(item.ticker)) byTicker.set(item.ticker, []);
    byTicker.get(item.ticker).push(item);
  }
  if (state.selected !== historyLastSelection) {
    const item = selected();
    if (item) {
      historyOpenTickers.set(item.ticker,true);
      historyOpenRuns.set(item.id,true);
    }
    historyLastSelection = state.selected;
  }
  for (const [ticker, items] of byTicker) {
    const group = el('details','history-ticker');
    group.open = query ? true : (historyOpenTickers.get(ticker) ?? byTicker.size === 1);
    const heading = el('summary','history-ticker-heading');
    heading.append(icon('chevron'));
    const label = el('span','history-ticker-label');
    label.append(el('strong','',ticker),el('small','',items[0].company || ticker));
    heading.append(label,el('span','count',items.length));
    group.append(heading);
    group.addEventListener('toggle', () => {
      if (group.isConnected && !query) historyOpenTickers.set(ticker,group.open);
    });
    const entries = el('div','history-ticker-runs');
    const estimations = items.filter(item => ['request','valuation'].includes(item.kind));
    const checks = items.filter(item => !['request','valuation'].includes(item.kind));
    if (estimations.length) {
      entries.append(el('h3','history-category','Estimations'));
      for (const item of estimations) entries.append(historyEstimation(item));
    }
    if (checks.length) {
      entries.append(el('h3','history-category','Standalone checks'));
      for (const item of checks) entries.append(historyRunLink(item));
    }
    group.append(entries);
    node.append(group);
  }
  if (!filtered.length) node.append(el('p','sidebar-empty',query ? 'No matching research.' : 'No saved research yet.'));
}
function sectionHeading(text) {
  const wrap = el('div','section-heading');
  wrap.append(el('h2','',text));
  return wrap;
}
function routeLink(id, tab, text, glyph) {
  const a = el('a','text-action',text);
  a.href = hashFor(id,tab);
  a.append(icon(glyph));
  return a;
}
function identity(item) {
  const head = el('div','identity');
  const info = el('div');
  const meta = el('div','identity-meta');
  meta.append(el('span','ticker',item.ticker),el('span','',kindNames[item.kind] || humanize(item.kind)),el('span','dot-sep','·'),el('span','',historyDate(item,true)));
  info.append(meta,el('h1','',item.company || item.ticker));
  const dispatchLabels = {submitted:'Submitted',sending:'Sending to Codex',uncertain:'Delivery unconfirmed',invalid:'Needs review'};
  const entry = stageWorkflows.get(item.id);
  const running = entry?.activeStage || entry?.snapshot?.stages.some(stage => pendingJob(stage));
  const label = running ? 'Stage in progress' : (entry?.snapshot || item.stageProgress ? null : dispatchLabels[item.dispatchStatus])
    || (item.status === 'failed' && item.kind !== 'readiness' ? 'Failed' : (statusNames[item.status] || humanize(item.status)));
  const badge = el('span','status',label);
  if (/^[a-z_-]+$/i.test(item.status)) badge.classList.add(item.status);
  head.append(info,badge);
  return head;
}
function updateBreadcrumbs(item) {
  const crumbs = document.querySelector('.breadcrumbs');
  if (!crumbs) return;
  crumbs.replaceChildren(icon('book'));
  if (!item) {
    crumbs.append(el('strong','','Cohilo'));
    return;
  }
  crumbs.append(el('span','',item.ticker),el('span','crumb-separator','/'));
  const run = el('a','',kindNames[item.kind] + ' · ' + historyDate(item,true));
  run.href = hashFor(item.id,'overview');
  crumbs.append(run,el('span','crumb-separator','/'),el('strong','',tabs[state.tab]?.[0] || 'Overview'));
}
function tabList(item) {
  const nav = el('nav','tabbar');
  nav.setAttribute('aria-label','Selected research');
  for (const [key,[title,glyph]] of Object.entries(tabs)) {
    const a = linkedText(el('a','tab'),glyph,title);
    a.href = hashFor(item.id,key);
    if (key === state.tab) { a.classList.add('active'); a.setAttribute('aria-current','page'); }
    nav.append(a);
  }
  return nav;
}
function missing(value) {
  return value === null || value === undefined || /^(?:|—|–|-|n\/?a|not (?:available|published|provided|found|reported|retrieved)(?:\b.*)?|unavailable|missing(?:\b.*)?)$/i.test(String(value).trim());
}
function horizon(periods) {
  const panel = el('section','card horizon');
  panel.append(linkedText(el('h2','eyebrow'),'bars','Forecast coverage'));
  const complete = periods.filter(p => !missing(p.eps) && !missing(p.revenue)).length;
  const value = el('div','horizon-value',complete);
  value.append(el('small','',' / ' + periods.length));
  panel.append(value,el('p','','Fiscal years with both EPS and revenue'));
  const chart = el('div','horizon-chart');
  for (const row of periods) {
    const n = Number(!missing(row.eps)) + Number(!missing(row.revenue));
    const p = el('div','period-mini ' + ['', 'some', 'full'][n]);
    const year = String(row.year).replace(/^FY\s*/i,'');
    p.title = 'FY' + year + ' · ' + n + ' of 2 metrics present';
    p.append(el('i'),el('small','','FY' + year.slice(-2)));
    chart.append(p);
  }
  panel.append(chart);
  return panel;
}
function metrics(data) {
  const sec = el('section','section');
  const container = el('dl','metric-grid');
  for (const v of data) {
    const d = el('div','card metric');
    d.append(el('dt','',v.label),el('dd','',v.value ?? 'Unavailable'));
    container.append(d);
  }
  sec.append(sectionHeading('Run metrics'),container);
  return sec;
}
function periodTable(periods, showProviderYear) {
  const sec = el('section','section');
  const shell = el('div','table-shell');
  const tbl = el('table');
  tbl.setAttribute('aria-label','Annual earnings per share and revenue forecasts');
  const head = tbl.createTHead().insertRow();
  for (const label of ['Fiscal year','Earnings per share (EPS)','Revenue']) {
    const th = el('th','',label);
    th.scope = 'col';
    head.append(th);
  }
  const tbody = tbl.createTBody();
  for (const row of periods) {
    const tr = tbody.insertRow();
    const year = 'FY' + String(row.year).replace(/^FY\s*/i,'');
    const th = el('th','',year);
    th.scope = 'row';
    if (showProviderYear?.years.has(year)) {
      const link = el('button','year-link',year);
      link.type = 'button';
      link.setAttribute('aria-label','Show provider results for ' + year);
      link.addEventListener('click', () => showProviderYear.open(year));
      th.replaceChildren(link);
    }
    tr.append(th);
    for (const key of ['eps','revenue']) {
      const v = row[key];
      const absent = missing(v);
      const cell = el('td',absent ? 'missing' : '',absent && (!v || /^[-—–]$/.test(v)) ? 'Unavailable' : v);
      if (row[key + '_source']) {
        const source = el('details','cell-source');
        source.append(el('summary','','Source'),el('p','',row[key + '_source']));
        cell.append(source);
      }
      tr.append(cell);
    }
  }
  shell.append(tbl);
  sec.append(sectionHeading('Annual forecasts'),shell);
  return sec;
}
const providerStatuses = {
  accepted: 'Used in forecast',
  comparison_only: 'Comparison only',
  access_restricted: 'Access restricted',
  not_attempted: 'Not checked',
  not_returned: 'No figure returned',
  unknown: 'Outcome unknown'
};
function providerCell(result, metric) {
  const cell = el('td');
  const status = Object.hasOwn(providerStatuses,result.status) ? result.status : 'unknown';
  const line = el('div','provider-result');
  if (!missing(result.value)) line.append(el('strong','provider-value',result.value));
  line.append(el('span','provider-status ' + status,providerStatuses[status]));
  const metricLabel = el('span','provider-metric',metric);
  metricLabel.setAttribute('aria-hidden','true');
  cell.append(metricLabel,line);
  if (result.reason) cell.append(el('p','provider-reason',result.reason));
  return cell;
}
function providerTable(year, rows) {
  const table = el('table','provider-table');
  table.setAttribute('aria-label',year + ' provider results for earnings per share and revenue');
  const header = table.createTHead().insertRow();
  for (const name of ['Provider','Earnings per share (EPS)','Revenue']) {
    const th = el('th','',name);
    th.scope = 'col';
    header.append(th);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    const name = el('th','provider-name',row.provider);
    name.scope = 'row';
    if (row.publicPage && URL.canParse(row.publicPage)) {
      const url = new URL(row.publicPage);
      if (url.protocol === 'https:' && url.hostname !== location.hostname && !url.username && !url.password) {
        const link = el('a','provider-url','Open website');
        link.href = url.href;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.setAttribute('aria-label','Open ' + row.provider + ' website in a new tab');
        link.append(icon('link'));
        name.append(link);
      }
    }
    tr.append(name);
    const {eps,revenue} = row;
    if (missing(eps.value) && missing(revenue.value) && eps.status === revenue.status && eps.reason === revenue.reason) {
      const cell = providerCell(eps,'EPS and revenue');
      cell.colSpan = 2;
      tr.append(cell);
    } else {
      tr.append(providerCell(eps,'Earnings per share (EPS)'),providerCell(revenue,'Revenue'));
    }
  }
  return table;
}
function providerBreakdown(rows) {
  const years = new Map();
  for (const row of rows) {
    const year = 'FY' + String(row.year).replace(/^FY\s*/i,'');
    if (!years.has(year)) years.set(year,[]);
    years.get(year).push(row);
  }
  const section = el('section','section provider-breakdown');
  const picker = el('div','provider-year-picker');
  picker.setAttribute('role','tablist');
  picker.setAttribute('aria-label','Provider results by fiscal year');
  const shell = el('div','provider-shell');
  section.append(sectionHeading('Provider results by fiscal year'),shell);
  shell.append(picker);
  const tabs = new Map();
  function select(year, focus) {
    for (const [label,{tab,panel}] of tabs) {
      const active = year === label;
      tab.setAttribute('aria-selected',String(active));
      tab.tabIndex = active ? 0 : -1;
      panel.hidden = !active;
    }
    if (focus) tabs.get(year).tab.focus();
  }
  for (const [year,providers] of years) {
    const i = tabs.size;
    const tab = el('button','provider-year',year);
    tab.type = 'button';
    tab.setAttribute('role','tab');
    tab.id = 'provider-year-' + i;
    const panel = el('div','provider-year-panel');
    panel.id = 'provider-results-' + i;
    panel.setAttribute('role','tabpanel');
    panel.setAttribute('aria-labelledby',tab.id);
    panel.tabIndex = 0;
    tab.setAttribute('aria-controls',panel.id);
    tab.addEventListener('click', () => select(year,false));
    tab.addEventListener('keydown', event => {
      const labels = [...years.keys()];
      const index = {ArrowRight:(i+1)%labels.length, ArrowLeft:(i+labels.length-1)%labels.length, Home:0, End:labels.length-1}[event.key];
      if (index === undefined) return;
      event.preventDefault();
      select(labels[index],true);
    });
    const withFigures = providers.filter(row => !missing(row.eps.value) || !missing(row.revenue.value)).length;
    const count = el('p','provider-count',withFigures + ' of ' + providers.length +
      (providers.length === 1 ? ' provider supplied' : ' providers supplied') + ' a figure for ' + year + '.');
    panel.append(count,providerTable(year,providers));
    tabs.set(year,{tab,panel});
    picker.append(tab);
    shell.append(panel);
  }
  select(years.keys().next().value,false);
  return {section,years,open:year => { select(year,true); section.scrollIntoView({block:'start'}); }};
}
function evidence(item) {
  const holder = el('div','evidence-grid');
  holder.dataset.valuationEvidence = item.id;
  const documents = el('section','card');
  documents.append(el('h2','panel-title','Source files'));
  if (item.files?.length) {
    const ul = el('ul','file-list');
    for (const file of item.files) {
      const li = el('li');
      const link = linkedText(el('a','file-link'),'file',file.label);
      link.href = 'api/file?' + new URLSearchParams({record:item.id,path:file.path});
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.append(icon('link'));
      li.append(link);
      ul.append(li);
    }
    documents.append(ul);
  } else {
    documents.append(el('p','muted','No source files attached to this record.'));
  }
  const notes = el('section','card');
  notes.append(el('h2','panel-title','Research notes'));
  if (item.details?.length) {
    const ul = el('ul','notes');
    for (const detail of item.details) ul.append(el('li','',detail));
    notes.append(ul);
  } else {
    notes.append(el('p','muted','No additional notes were saved for this run.'));
  }
  holder.append(documents,notes);
  return holder;
}
function requestActions(item) {
  const card = el('section','card section');
  card.append(el('h2','panel-title','Research request'));
  const actions = el('div','request-actions');
  const info = el('p','request-info');
  info.setAttribute('role','status');
  const open = linkedText(el('a','primary'),'list','Open stages');
  open.href = hashFor(item.id,'stages');
  actions.append(open);
  if (item.handoff) {
    const copy = linkedText(el('button','secondary'),'chat','Copy research prompt');
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(item.handoff);
        info.textContent = 'Prompt copied. Paste it into your project chat.';
      } catch {
        const field = el('textarea');
        field.className = 'handoff-field';
        field.value = item.handoff;
        field.readOnly = true;
        field.setAttribute('aria-label','Research prompt to copy');
        actions.after(field);
        field.select();
        info.textContent = 'Select and copy the prompt for your project chat.';
        copy.disabled = true;
      }
    });
    actions.append(copy);
  }
  const messages = {submitted:'Submitted to Codex. Saved results will appear in this workspace.',sending:'This request is being dispatched to Codex.',uncertain:'Delivery is unconfirmed. Check your project chat before starting another run.',invalid:'The saved result needs review. Use the research prompt to follow up in your project chat.'};
  info.textContent = messages[item.dispatchStatus] || (state.dispatchMode === 'worker'
    ? 'Open Stages to queue research for the agent.' : state.dispatchAvailable ? 'Run this request using your local Codex account, or take the prompt to your project chat.' : 'Copy the prompt to continue this request in your project chat.');
  card.append(actions,info);
  return card;
}
function overview(item) {
  const content = el('div');
  const showHorizon = item.kind === 'forecast' && item.periods?.length > 0;
  const grid = el('div','overview-grid' + (showHorizon ? '' : ' single'));
  const summary = el('section','card summary-card');
  summary.append(linkedText(el('div','eyebrow'),'book','Run summary'),el('h2','',item.title),el('p','',item.summary || 'This run has no saved summary.'),routeLink(item.id,'stages','Review workflow','arrow'));
  grid.append(summary);
  if (showHorizon) grid.append(horizon(item.periods));
  content.append(grid);
  if (item.kind === 'request') content.append(requestActions(item));
  const shownMetrics = (item.metrics || []).filter(metric => !showHorizon || metric.label !== 'Years with both estimates');
  if (shownMetrics.length) content.append(metrics(shownMetrics));
  const providers = item.kind === 'forecast' && item.providerMatrix?.length ? providerBreakdown(item.providerMatrix) : null;
  if (item.periods?.length) content.append(periodTable(item.periods,providers));
  if (providers) content.append(providers.section);
  if (item.files?.length || item.details?.length) {
    const foot = el('div','section');
    foot.append(routeLink(item.id,'evidence','View evidence and source files','arrow'));
    content.append(foot);
  }
  return content;
}
const stageStatuses = {
  awaiting_review:'Needs review', approved:'Approved', blocked:'Blocked', not_started:'Waiting',
  stale:'Needs rerun', ready_to_run:'Ready to send', queued:'Awaiting result', invalid:'Needs repair'
};
const workerJobLabels = {
  queued:'Waiting for a worker', running:'Agent running', failed:'Agent failed',
  timed_out:'Timed out', cancelled:'Cancelled'
};
function pendingJob(stage) {
  return ['sending','submitted','queued','running'].includes(stage.job?.status);
}
function stageIsInProgress(stage, entry) {
  return entry?.activeStage === stage.id || (!entry?.refreshError && pendingJob(stage));
}
function stageStatusLabel(stage, entry) {
  const workerLabel = stage.job?.execution && workerJobLabels[stage.job.status];
  if (workerLabel) return entry?.refreshError && pendingJob(stage) ? 'Reconnecting' : workerLabel;
  if (stageIsInProgress(stage,entry)) return stage.job?.status === 'sending' ? 'Sending request' : 'In progress';
  if (stage.job?.status === 'uncertain') return 'Delivery unconfirmed';
  if (stage.status === 'stale' && !stage.output) return 'Waiting for inputs';
  return stageStatuses[stage.status] || humanize(stage.status);
}
function stageLink(record, stage) {
  return hashFor(record,'stages') + '&stage=' + encodeURIComponent(stage);
}
function stageFileLink(item, stage, direction, label, documentId) {
  const query = {record:item.id,stage:stage.id,direction};
  if (documentId) query.document = documentId;
  const a = linkedText(el('a','text-action'),'link',label);
  a.href = 'api/stages/artifact?' + new URLSearchParams(query);
  a.target = '_blank';
  a.rel = 'noopener';
  return a;
}
function jsonBranch(value, label, depth = 0) {
  const compound = value !== null && typeof value === 'object';
  if (!compound) {
    const row = el('div','json-value');
    if (label !== null) row.append(el('span','json-key',label + ' '));
    row.append(el('span',typeof value === 'string' ? 'json-string' : 'json-literal',JSON.stringify(value)));
    return row;
  }
  const entries = Object.entries(value);
  const branch = el('details','json-branch');
  const title = (label === null ? (Array.isArray(value) ? 'Array' : 'Object') : label);
  branch.append(el('summary','',title + ' · ' + entries.length + (Array.isArray(value) ? ' items' : ' fields')));
  if (depth === 0) branch.open = true;
  let filled = false;
  const populate = () => {
    if (filled || !branch.open) return;
    filled = true;
    const children = el('div','json-children');
    for (const [key,child] of entries) children.append(jsonBranch(child,key,depth + 1));
    branch.append(children);
  };
  branch.addEventListener('toggle',populate);
  populate();
  return branch;
}
function stageArtifact(item, stage, direction) {
  const artifact = stage[direction];
  const details = el('details','stage-artifact');
  details.append(el('summary','',direction === 'input' ? 'Input JSON' : 'Output JSON'));
  if (!artifact) {
    details.append(el('p','muted','No ' + direction + ' has been saved for this stage.'));
    return details;
  }
  const meta = el('div','artifact-meta');
  if (artifact.data?.as_of) meta.append(el('small','','Saved cutoff ' + historyDate({date:artifact.data.as_of},true)));
  meta.append(el('code','',artifact.path),stageFileLink(item,stage,direction,'Open JSON'));
  const copy = el('button','text-action','Copy JSON');
  copy.type = 'button';
  copy.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(artifact.data,null,2));
      copy.textContent = 'Copied';
    } catch { copy.textContent = 'Open JSON to copy'; }
  });
  meta.append(copy);
  if (artifact.hash) meta.append(el('small','','SHA-256 ' + artifact.hash));
  details.append(meta,jsonBranch(artifact.data,null));
  return details;
}
function summaryContent(value) {
  if (typeof value === 'string') return el('p','summary-prose',value);
  const wrap = el('div','document-summary');
  if (Array.isArray(value)) {
    const list = el('ul');
    for (const child of value) {
      const li = el('li');
      li.append(summaryContent(child));
      list.append(li);
    }
    wrap.append(list);
    return wrap;
  }
  if (value && typeof value === 'object' && typeof value.text === 'string') {
    wrap.append(el('p','summary-prose',value.text));
    if (value.claim_type === 'analytical_judgment') wrap.append(el('small','summary-source','Analyst interpretation'));
    if (value.source_ids?.length) wrap.append(el('small','summary-source','Sources ' + value.source_ids.join(', ')));
    return wrap;
  }
  if (value && typeof value === 'object') {
    for (const [key,child] of Object.entries(value)) {
      if (key === 'financial_point_ids') continue;
      const line = el('div','summary-field');
      line.append(el('strong','',humanize(key)),summaryContent(child));
      wrap.append(line);
    }
    return wrap;
  }
  return el('p','muted',value === null || value === undefined ? 'Not supplied' : String(value));
}
function stageFiles(item, stage) {
  const documentPaths = new Set((stage.documents || []).flatMap(doc => [doc.sourcePath,doc.summaryPath]));
  const files = (stage.files || []).filter(file => !documentPaths.has(file.path));
  if (!files.length) return null;
  const section = el('section','stage-linked-files');
  section.append(sectionHeading('Saved files'));
  const addLinks = (container, rows) => {
    for (const file of rows) container.append(stageFileLink(item,stage,'artifact',file.label || file.id,file.id));
  };
  const first = el('div','stage-file-links');
  addLinks(first,files.slice(0,5));
  section.append(first);
  if (files.length > 5) {
    const more = el('details','stage-more-files');
    more.append(el('summary','','Show ' + (files.length - 5) + ' more files'));
    const rest = el('div','stage-file-links');
    addLinks(rest,files.slice(5));
    more.append(rest);
    section.append(more);
  }
  return section;
}
function stageDocuments(item, stage) {
  const section = el('section','stage-documents');
  section.append(sectionHeading('Earnings reports and summaries'));
  for (const doc of stage.documents) {
    const detail = el('details','document-review');
    const header = el('summary');
    const title = el('span');
    title.append(el('strong','',doc.title || doc.id),el('small','',doc.period || 'Period unavailable'));
    header.append(title);
    const links = el('div','document-links');
    if (doc.sourcePath) links.append(stageFileLink(item,stage,'source','Open original',doc.id));
    if (doc.summaryPath) links.append(stageFileLink(item,stage,'summary','Open summary JSON',doc.id));
    detail.append(header,links,summaryContent(doc.summary));
    section.append(detail);
  }
  return section;
}
function stageDraft(item, stage) {
  const key = item.id + ':' + stage.id;
  const signature = JSON.stringify([stage.output?.hash,stage.review?.comment,stage.review?.customization,stage.review?.selections]);
  const existing = stageDrafts.get(key);
  if (!existing || (!existing.dirty && existing.signature !== signature)) {
    stageDrafts.set(key,{signature,
      comment:stage.review?.comment || '',
      customization:JSON.stringify(stage.review?.customization || {},null,2),
      selections:JSON.parse(JSON.stringify(stage.review?.selections || {})),dirty:false,
      reviewTableErrors:{},reviewTableRaw:{}
    });
  }
  return stageDrafts.get(key);
}
function forecastChoices(item, stage, draft) {
  return forecastReviewTables(item,stage,draft);
}
function workflowState(item) {
  if (!stageWorkflows.has(item.id)) stageWorkflows.set(item.id,{
    snapshot:null,loading:false,error:'',refreshError:'',selected:'',busy:false,message:'',
    activeStage:'',pendingAction:'',refreshVersion:0,lastChecked:null,checkingStatus:false
  });
  return stageWorkflows.get(item.id);
}
function stageDetailKey(detail, holder) {
  const parts = [];
  for (let node = detail; node && node !== holder; node = node.parentElement) {
    if (node.tagName === 'DETAILS') {
      const summary = [...node.children].find(child => child.tagName === 'SUMMARY');
      parts.unshift(node.className + ':' + (summary?.textContent || ''));
    }
  }
  return parts.join('/');
}
function refreshStageView(item, holder) {
  const live = holder.isConnected ? holder : document.querySelector('.workflow-view');
  if (live?.dataset.record !== item.id) return;
  const stage = live.dataset.stage;
  const expanded = new Map([...live.querySelectorAll('details')].map(detail => [stageDetailKey(detail,live),detail.open]));
  const focused = live.contains(document.activeElement) ? document.activeElement : null;
  const focusKey = focused?.dataset.reviewField || focused?.getAttribute('aria-label');
  const selection = focused && typeof focused.selectionStart === 'number'
    ? [focused.selectionStart,focused.selectionEnd,focused.selectionDirection] : null;
  const scroll = {x:window.scrollX,y:window.scrollY};
  const diagram = live.querySelector('.stage-flow-scroll');
  const diagramScroll = diagram?.scrollLeft;
  const tableScroll = new Map([...live.querySelectorAll('.review-table-scroll')].map(table =>
    [table.dataset.reviewTableId,{left:table.scrollLeft,top:table.scrollTop}]));
  paintStages(item,live);
  if (stage !== live.dataset.stage) return;
  for (const detail of live.querySelectorAll('details')) {
    const key = stageDetailKey(detail,live);
    if (expanded.has(key)) detail.open = expanded.get(key);
  }
  if (focusKey) {
    const replacement = [...live.querySelectorAll('textarea,select,input')].find(control =>
      (control.dataset.reviewField || control.getAttribute('aria-label')) === focusKey);
    if (replacement && !replacement.disabled) {
      replacement.focus({preventScroll:true});
      if (selection && typeof replacement.setSelectionRange === 'function') replacement.setSelectionRange(...selection);
    }
  }
  const newDiagram = live.querySelector('.stage-flow-scroll');
  if (newDiagram && diagramScroll !== undefined) newDiagram.scrollLeft = diagramScroll;
  for (const table of live.querySelectorAll('.review-table-scroll')) {
    const saved = tableScroll.get(table.dataset.reviewTableId);
    if (saved) { table.scrollLeft = saved.left; table.scrollTop = saved.top; }
  }
  window.scrollTo(scroll.x,scroll.y);
}
function updateStageSync(entry, holder) {
  const live = holder.isConnected ? holder : document.querySelector('.workflow-view');
  if (live?.dataset.record !== holder.dataset.record) return;
  const label = live.querySelector('.stage-sync-status');
  if (!label) return;
  label.textContent = entry.refreshError ? 'Connection interrupted · retrying automatically'
    : 'Updates automatically' + (entry.lastChecked ? ' · checked ' + new Date(entry.lastChecked).toLocaleTimeString('en-GB') : '');
}
async function loadStages(item, holder, force = false) {
  const entry = workflowState(item);
  if (entry.loading || entry.busy) return;
  if (entry.snapshot && !force) return paintStages(item,holder);
  const version = entry.refreshVersion;
  const previous = JSON.stringify(entry.snapshot);
  const previousError = entry.refreshError;
  const checkingStatus = entry.checkingStatus;
  entry.loading = true;
  try {
    const snapshot = await api('api/stages?' + new URLSearchParams({record:item.id}));
    if (entry.refreshVersion !== version || entry.busy) return;
    entry.snapshot = snapshot;
    if (entry.checkingStatus) {
      entry.checkingStatus = false;
      entry.error = '';
      entry.message = 'Reconnected. Showing the latest saved stage status.';
    }
    entry.refreshError = '';
    entry.lastChecked = Date.now();
  } catch (err) {
    if (entry.refreshVersion === version && !entry.busy) entry.refreshError = err.message;
  }
  finally {
    entry.loading = false;
    if (entry.refreshVersion === version && !entry.busy) {
      if (previous !== JSON.stringify(entry.snapshot) || previousError !== entry.refreshError || checkingStatus !== entry.checkingStatus || !entry.snapshot) refreshStageView(item,holder);
      updateStageSync(entry,holder);
      historyList();
      if (state.selected === item.id && previous !== JSON.stringify(entry.snapshot)) {
        document.querySelector('.identity')?.replaceWith(identity(selected() || item));
      }
    }
  }
}
async function pollCurrentStages() {
  if (document.visibilityState !== 'visible') return;
  const item = selected();
  const holder = document.querySelector('.workflow-view');
  if (item && holder?.dataset.record === item.id) await loadStages(item,holder,true);
}
function jobTimestamp(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? '' : date.toISOString().slice(0,19).replace('T',' ') + ' UTC';
}
function jobExecutionDetails(execution) {
  const details = el('dl','job-execution');
  function row(label, value) {
    if (value) details.append(el('dt','',label),el('dd','',value));
  }
  if (execution.attempt_count > 0) row('Attempt',String(execution.attempt_count));
  if (execution.billing_mode === 'codex') row('Billing','Codex allowance');
  if (execution.billing_mode === 'api') row('Billing','API billing');
  row('Worker',execution.worker_id);
  if (execution.heartbeat_at) row('Last heartbeat',jobTimestamp(execution.heartbeat_at));
  if (execution.status === 'queued' && execution.queue_expires_at) row('Queue deadline',jobTimestamp(execution.queue_expires_at));
  if (execution.status === 'running' && execution.deadline) row('Run deadline',jobTimestamp(execution.deadline));
  if (execution.status === 'running') row('Progress',execution.progress);
  row('Error',execution.error);
  return details;
}
function stageJob(item, stage, entry, holder) {
  const job = stage.job;
  const execution = job.execution;
  const worker = !!execution || state.dispatchMode === 'worker';
  const panel = el('div','stage-job');
  const labels = {
    ready:worker ? 'Ready to queue' : 'Ready to send',sending:'Sending to Codex',submitted:'In progress · awaiting agent result',
    ...workerJobLabels, uncertain:'Delivery unconfirmed · check the project chat',
    completed:'Agent finished',complete:'Agent finished',invalid:'Result needs attention'
  };
  const changing = entry.activeStage === stage.id;
  const pendingLabels = {dispatch:worker ? 'Queuing stage…' : 'Sending to Codex…',cancel:'Cancelling job…',retry:'Queuing retry…'};
  let label = changing ? (pendingLabels[entry.pendingAction] || 'Preparing stage request…') : labels[job.status] || humanize(job.status);
  if (!changing && entry.refreshError && pendingJob(stage)) label = 'Reconnecting · last known status: ' + label;
  panel.append(el('h3','',worker ? 'Agent job' : 'Agent request'));
  const progress = el('p','job-progress',label);
  progress.setAttribute('role','status');
  if (stageIsInProgress(stage,entry)) progress.prepend(el('span','progress-spinner'));
  panel.append(progress);
  if (execution) panel.append(jobExecutionDetails(execution));
  const actions = el('div','review-actions');
  function control(action, label, glyph, primary = false) {
    const button = linkedText(el('button',primary ? 'primary' : 'secondary'),glyph,label);
    button.type = 'button';
    button.disabled = entry.busy || entry.checkingStatus || (!!entry.refreshError && !!execution);
    button.addEventListener('click', () => changeJob(item,stage,entry,holder,action));
    actions.append(button);
  }
  if (state.dispatchAvailable && job.status === 'ready') control('dispatch',worker ? 'Queue saved stage' : 'Send to Codex','send',true);
  if (execution && ['queued','running'].includes(job.status)) control('cancel','Cancel job','close');
  if (execution && ['failed','timed_out'].includes(job.status)) control('retry','Retry saved job','history',true);
  if (!worker && job.prompt) {
    const copy = linkedText(el('button','secondary'),'chat','Copy request');
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(job.prompt);
        entry.message = 'Agent request copied. Paste it into the project chat.';
        paintStages(item,holder);
      } catch {
        const area = el('textarea','handoff-field');
        area.value = job.prompt;
        area.readOnly = true;
        panel.append(area);
        area.select();
      }
    });
    actions.append(copy);
  }
  if (actions.children.length) panel.append(actions);
  if (job.prompt) {
    const prompt = el('details','job-prompt');
    prompt.append(el('summary','','View agent request'),el('pre','',job.prompt));
    panel.append(prompt);
  }
  return panel;
}
function postStageDispatch(item, stage) {
  return api('api/stages/dispatch',{record:item.id,stage:stage.id,job:stage.job.id});
}
function stageActionError(entry, error) {
  entry.message = '';
  if (error.status >= 400 && error.status < 500 && error.status !== 408) {
    entry.error = error.message;
    return;
  }
  entry.checkingStatus = true;
  entry.error = 'The request could not be confirmed. Reconnecting to check the saved stage status.';
}
async function changeJob(item, stage, entry, holder, action) {
  if (entry.busy || entry.checkingStatus) return;
  window.history.replaceState(null,'',stageLink(item.id,stage.id));
  entry.busy = true;
  entry.activeStage = stage.id;
  entry.pendingAction = action;
  entry.refreshVersion += 1;
  entry.error = ''; entry.message = '';
  paintStages(item,holder);
  try {
    const result = action === 'dispatch' ? await postStageDispatch(item,stage)
      : await api('api/jobs/' + encodeURIComponent(stage.job.execution.job_id) + '/' + action,{});
    entry.snapshot = result.workflow;
    entry.message = result.message || '';
  } catch (error) { stageActionError(entry,error); }
  finally {
    entry.busy = false; entry.activeStage = ''; entry.pendingAction = '';
    refreshStageView(item,holder);
    pollCurrentStages();
  }
}
function reviewForm(item, stage, entry, holder) {
  const draft = stageDraft(item,stage);
  const form = el('form','stage-review-form');
  form.append(sectionHeading('Your review'));
  const label = el('label','review-label','Feedback for the agent');
  const comment = el('textarea');
  comment.dataset.reviewField = 'comment';
  comment.rows = 3;
  comment.maxLength = 4000;
  comment.value = draft.comment;
  comment.placeholder = stage.id === 'earnings_reports' ? 'What should the earnings summaries cover in more detail?' : 'Add a correction, question or instruction for the next run…';
  comment.addEventListener('input',() => { draft.comment = comment.value; draft.dirty = true; });
  label.append(comment);
  form.append(label);
  const advanced = el('details','customize-stage');
  advanced.append(el('summary','','Customize the next run'));
  advanced.append(el('p','muted','Add JSON input changes for the agent to apply and validate.'));
  const custom = el('textarea','json-editor');
  custom.dataset.reviewField = 'customization';
  custom.setAttribute('aria-label','JSON input changes');
  custom.spellcheck = false;
  custom.rows = 5;
  custom.maxLength = 16000;
  custom.value = draft.customization;
  custom.addEventListener('input',() => {
    draft.customization = custom.value;
    draft.dirty = true;
    updateReviewControls();
  });
  custom.addEventListener('change',() => {
    try {
      const parsed = JSON.parse(draft.customization);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return;
      draft.reviewTableRaw = {};
      draft.reviewTableErrors = {};
      draft.reviewTableModes = {};
      refreshStageView(item,holder);
    } catch { /* Keep the unfinished JSON and table draft intact. */ }
  });
  advanced.append(custom);
  form.append(advanced);
  const actions = el('div','review-actions');
  const save = el('button','secondary','Save review');
  save.type = 'button';
  const approve = linkedText(el('button','primary'),'check','Approve and continue');
  approve.type = 'button';
  approve.disabled = entry.busy || !stage.canApprove;
  const worker = state.dispatchMode === 'worker';
  const runLabel = worker ? (stage.job || stage.output ? 'Queue new run' : 'Queue stage') : (stage.output ? 'Rerun from this stage' : 'Run this stage');
  const rerun = linkedText(el('button','secondary'),'history',runLabel);
  rerun.type = 'button';
  rerun.disabled = entry.busy || !stage.canRun || pendingJob(stage) || stage.job?.status === 'uncertain';
  save.disabled = entry.busy;
  const validation = el('p','review-table-validation');
  validation.setAttribute('role','alert');
  const proposalHint = el('p','review-hint');
  function updateReviewControls() {
    const errors = Object.values(draft.reviewTableErrors || {});
    let customization;
    try {
      customization = JSON.parse(draft.customization);
      if (!customization || typeof customization !== 'object' || Array.isArray(customization)) throw new Error('Use a JSON object for input changes.');
      if (Object.hasOwn(customization,'review_values') && (!customization.review_values || typeof customization.review_values !== 'object' || Array.isArray(customization.review_values))) throw new Error('Review values must be a JSON object.');
    } catch (error) { errors.push('Check the input changes: ' + error.message); }
    const changes = customization?.review_values || {};
    const rows = new Map((stage.reviewTables || []).flatMap(table => table.rows || []).map(row => [row.id,row]));
    const pendingProposal = Object.entries(changes).some(([id,choice]) =>
      id.startsWith('forecast:') || !rows.has(id) || choice?.value !== rows.get(id).original);
    const invalid = errors.length > 0;
    validation.textContent = errors.join(' ');
    validation.hidden = !invalid;
    proposalHint.textContent = pendingProposal ? 'Your proposed values are saved for the agent to apply and verify when you rerun this stage.' : '';
    proposalHint.hidden = !pendingProposal;
    const unavailable = entry.busy || entry.checkingStatus || (!!stage.job?.execution && !!entry.refreshError);
    save.disabled = unavailable || invalid;
    rerun.disabled = unavailable || invalid || !stage.canRun || pendingJob(stage) || stage.job?.status === 'uncertain';
    approve.disabled = unavailable || invalid || pendingProposal || !stage.canApprove;
  }
  draft.onReviewTablesChange = () => {
    custom.value = draft.customization;
    updateReviewControls();
  };
  const operate = async action => {
    if (entry.busy || entry.checkingStatus) return;
    if (Object.keys(draft.reviewTableErrors || {}).length) {
      entry.error = 'Correct the highlighted table entries before saving or running this stage.';
      refreshStageView(item,holder);
      return;
    }
    let customization;
    try {
      customization = JSON.parse(draft.customization, (key,value) => {
        if (typeof value === 'number' && !Number.isFinite(value)) throw new Error('Use finite numbers.');
        return value;
      });
      if (!customization || Array.isArray(customization) || typeof customization !== 'object') throw new Error('Use a JSON object for input changes.');
    } catch (err) {
      entry.error = 'Check the input changes. ' + err.message;
      paintStages(item,holder);
      return;
    }
    entry.busy = true;
    if (action === 'rerun') window.history.replaceState(null,'',stageLink(item.id,stage.id));
    entry.activeStage = action === 'rerun' ? stage.id : '';
    entry.pendingAction = action;
    entry.refreshVersion += 1;
    entry.error = '';
    entry.message = '';
    paintStages(item,holder);
    try {
      entry.snapshot = await api('api/stages',{
        record:item.id,stage:stage.id,action,revision:entry.snapshot.revision,
        comment:draft.comment,customization,selections:draft.selections
      });
      draft.dirty = false;
      stageDrafts.delete(item.id + ':' + stage.id);
      if (action === 'rerun') {
        const updated = entry.snapshot.stages.find(s => s.id === stage.id);
        entry.message = 'The stage request is saved. Dependent results will need review after it completes.';
        if (state.dispatchAvailable && updated?.job?.status === 'ready') {
          const result = await postStageDispatch(item,updated);
          entry.snapshot = result.workflow;
          entry.message = result.message;
        }
      } else if (action === 'approve') {
        entry.message = 'Stage approved.';
        if (entry.snapshot.nextStage) {
          entry.selected = entry.snapshot.nextStage;
          window.history.replaceState(null,'',stageLink(item.id,entry.selected));
        }
      } else entry.message = 'Review saved.';
    } catch (err) { stageActionError(entry,err); }
    finally {
      entry.busy = false; entry.activeStage = ''; entry.pendingAction = '';
      refreshStageView(item,holder);
      refresh();
      pollCurrentStages();
    }
  };
  save.addEventListener('click',() => operate('save'));
  approve.addEventListener('click',() => operate('approve'));
  rerun.addEventListener('click',() => operate('rerun'));
  actions.append(save,approve,rerun);
  form.append(validation,proposalHint,actions);
  updateReviewControls();
  if (!stage.canApprove && !stage.review?.approved) form.append(el('p','review-hint','Resolve the requirements above and save your review before approving this stage.'));
  if (entry.busy) for (const control of form.querySelectorAll('textarea,button,select')) control.disabled = true;
  form.addEventListener('submit',event => event.preventDefault());
  return form;
}
function stageFlowRows(stages) {
  const index = new Map(stages.map(stage => [stage.id,stage]));
  const depths = new Map();
  const depth = (stage, visiting = new Set()) => {
    if (depths.has(stage.id)) return depths.get(stage.id);
    if (visiting.has(stage.id)) return 0;
    const next = new Set(visiting).add(stage.id);
    const parents = (stage.dependsOn || []).map(id => index.get(id)).filter(Boolean);
    const value = parents.length ? 1 + Math.max(...parents.map(parent => depth(parent,next))) : 0;
    depths.set(stage.id,value);
    return value;
  };
  const levels = new Map();
  for (const stage of stages) {
    const level = depth(stage);
    if (!levels.has(level)) levels.set(level,[]);
    levels.get(level).push(stage);
  }
  const rows = [];
  let afterBranch = false;
  let sequence = [];
  const flush = () => {
    for (let offset = 0; offset < sequence.length; offset += 3) {
      const reverse = Math.floor(offset / 3) % 2 === 1;
      rows.push(sequence.slice(offset,offset + 3).map((stage,i) => ({stage,column:reverse ? 3 - i : i + 1})));
    }
    sequence = [];
  };
  for (const [,level] of [...levels].sort((a,b) => a[0] - b[0])) {
    if (level.length > 1) {
      flush();
      for (let offset = 0; offset < level.length; offset += 3) {
        rows.push(level.slice(offset,offset + 3).map((stage,i) => ({stage,column:i + 1})));
      }
      afterBranch = true;
    } else if (afterBranch) sequence.push(level[0]);
    else rows.push([{stage:level[0],column:2}]);
  }
  flush();
  return rows;
}
function stageFlowEdges(stages) {
  const index = new Map(stages.map(stage => [stage.id,stage]));
  const ancestors = (id, seen = new Set()) => {
    if (seen.has(id)) return seen;
    seen.add(id);
    for (const parent of index.get(id)?.dependsOn || []) ancestors(parent,seen);
    return seen;
  };
  return stages.flatMap(stage => {
    const parents = (stage.dependsOn || []).filter(id => index.has(id));
    return parents.filter(parent => !parents.some(other => other !== parent && ancestors(other).has(parent)))
      .map(parent => ({from:parent,to:stage.id}));
  });
}
function stageFlow(item, workflow, selectedStage, entry, holder) {
  const section = el('section','card stage-flow');
  section.setAttribute('aria-label','Estimation progress and stage flow');
  const header = el('div','stage-flow-heading');
  const title = el('div');
  title.append(el('h2','','Estimation progress'),el('p','','Select a stage to inspect its inputs, results and review.'));
  const approved = workflow.stages.filter(stage => stage.review?.approved).length;
  const progress = el('div','stage-flow-progress');
  const meter = el('progress');
  meter.max = workflow.stages.length;
  meter.value = approved;
  meter.setAttribute('aria-label','Stages approved');
  progress.append(el('strong','',approved + ' of ' + workflow.stages.length + ' approved'),meter);
  header.append(title,progress);
  section.append(header);
  const current = workflow.stages.find(stage => stageIsInProgress(stage,entry))
    || workflow.stages.find(stage => stage.canApprove && !stage.review?.approved)
    || workflow.stages.find(stage => stage.id === workflow.nextStage)
    || workflow.stages.find(stage => !stage.review?.approved);
  const currentText = el('p','stage-current-step');
  if (current) {
    currentText.append(el('span','','Current step'),el('strong','',current.title),el('span','',stageStatusLabel(current,entry)));
  } else currentText.append(el('strong','','All stages approved'));
  section.append(currentText);
  const graph = el('nav','stage-flow-graph');
  graph.setAttribute('aria-label','Stage dependency diagram');
  const connections = document.createElementNS(svgNS,'svg');
  connections.classList.add('stage-flow-edges');
  connections.setAttribute('aria-hidden','true');
  const markerId = 'stage-flow-arrow-' + item.id;
  const definitions = document.createElementNS(svgNS,'defs');
  const marker = document.createElementNS(svgNS,'marker');
  marker.setAttribute('id',markerId);
  marker.setAttribute('viewBox','0 0 10 10');
  marker.setAttribute('refX','9');
  marker.setAttribute('refY','5');
  marker.setAttribute('markerWidth','5');
  marker.setAttribute('markerHeight','5');
  marker.setAttribute('orient','auto-start-reverse');
  const arrow = document.createElementNS(svgNS,'path');
  arrow.setAttribute('d','M 0 0 L 10 5 L 0 10 z');
  arrow.setAttribute('fill','#81947c');
  marker.append(arrow);
  definitions.append(marker);
  connections.append(definitions);
  graph.append(connections);
  const nodes = new Map();
  const positions = new Map();
  stageFlowRows(workflow.stages).forEach((row,rowIndex) => {
    for (const {stage,column} of row) positions.set(stage.id,{row:rowIndex + 1,column});
  });
  // Keep the document and keyboard order consistent with the workflow itself.
  for (const stage of workflow.stages) {
    const running = stageIsInProgress(stage,entry);
    const node = el('a','stage-flow-node ' + (running ? 'in-progress' : stage.status));
    node.href = stageLink(item.id,stage.id);
    node.dataset.stageId = stage.id;
    const position = positions.get(stage.id);
    node.style.gridRow = String(position.row);
    node.style.gridColumn = String(position.column);
    if (stage.id === selectedStage.id) node.classList.add('selected');
    if (stage.id === current?.id) {
      node.classList.add('current-step');
      node.setAttribute('aria-current','step');
    }
    const parentTitles = (stage.dependsOn || []).map(id => workflow.stages.find(parent => parent.id === id)?.title || humanize(id));
    node.title = stage.title + ': ' + stageStatusLabel(stage,entry) + (parentTitles.length ? '. Requires ' + parentTitles.join(', ') : '');
    const indicator = el('span','stage-flow-indicator');
    indicator.setAttribute('aria-hidden','true');
    if (stage.review?.approved) indicator.append(icon('check'));
    else if (running) indicator.append(el('span','stage-progress-spinner'));
    const text = el('span','stage-flow-node-text');
    text.append(el('strong','',stage.title),el('small','',stageStatusLabel(stage,entry)));
    node.append(indicator,text);
    if (stage.id === selectedStage.id) node.append(el('span','stage-flow-viewing','Viewing'));
    graph.append(node);
    nodes.set(stage.id,node);
  }
  section.append(graph);
  const edges = stageFlowEdges(workflow.stages).map(edge => {
    const path = document.createElementNS(svgNS,'path');
    path.setAttribute('marker-end','url(#' + markerId + ')');
    connections.append(path);
    return {...edge,path};
  });
  const draw = () => {
    if (!graph.isConnected) return;
    const base = graph.getBoundingClientRect();
    connections.setAttribute('viewBox','0 0 ' + base.width + ' ' + base.height);
    for (const {from,to,path} of edges) {
      const source = nodes.get(from).getBoundingClientRect();
      const target = nodes.get(to).getBoundingClientRect();
      const sameRow = positions.get(from).row === positions.get(to).row;
      if (sameRow) {
        const right = target.left > source.left;
        const x1 = (right ? source.right : source.left) - base.left;
        const x2 = (right ? target.left : target.right) - base.left;
        const y = (source.top + source.bottom) / 2 - base.top;
        path.setAttribute('d','M ' + x1 + ' ' + y + ' H ' + x2);
      } else {
        const x1 = (source.left + source.right) / 2 - base.left;
        const y1 = source.bottom - base.top;
        const x2 = (target.left + target.right) / 2 - base.left;
        const y2 = target.top - base.top;
        const middle = (y1 + y2) / 2;
        path.setAttribute('d','M ' + x1 + ' ' + y1 + ' V ' + middle + ' H ' + x2 + ' V ' + y2);
      }
    }
  };
  queueMicrotask(() => {
    if (!graph.isConnected) return;
    draw();
    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(draw);
      observer.observe(graph);
      holder.stageFlowObserver = observer;
    }
  });
  return section;
}
function paintStages(item, holder) {
  if (!holder.isConnected) return;
  const entry = workflowState(item);
  holder.stageFlowObserver?.disconnect();
  holder.replaceChildren();
  if (!entry.snapshot) {
    holder.append(el('p','muted',entry.loading ? 'Loading workflow…' : entry.error || entry.refreshError || 'No workflow is available.'));
    if (!entry.loading) {
      const retry = el('button','secondary','Try again');
      retry.addEventListener('click',() => loadStages(item,holder,true));
      holder.append(retry);
    }
    return;
  }
  const workflow = entry.snapshot;
  const requestedStage = new URLSearchParams(location.hash.slice(1)).get('stage');
  const preferred = item.kind === 'forecast' ? 'forecasts' : item.kind === 'readiness' ? 'data_readiness' : item.kind === 'valuation' ? 'valuation' : workflow.nextStage;
  const stage = workflow.stages.find(s => s.id === (requestedStage || entry.selected || preferred)) || workflow.stages[0];
  entry.selected = stage.id;
  holder.dataset.stage = stage.id;
  const toolbar = el('div','workflow-toolbar');
  const sync = el('p','stage-sync-status',entry.refreshError || 'Updates automatically');
  if (entry.refreshError) sync.classList.add('sync-error');
  toolbar.append(sync);
  const refresh = linkedText(el('button','text-action'),'history','Check for updates');
  refresh.disabled = entry.busy || entry.loading;
  refresh.addEventListener('click',() => loadStages(item,holder,true));
  toolbar.append(refresh);
  holder.append(toolbar);
  holder.append(stageFlow(item,workflow,stage,entry,holder));
  const layout = el('div','stage-layout');
  const detail = el('div','stage-detail');
  const card = el('section','card stage-main');
  const heading = el('div','stage-heading');
  heading.append(el('h2','',stage.title),el('span','stage-status ' + (stageIsInProgress(stage,entry) ? 'in-progress' : stage.status),stageStatusLabel(stage,entry)));
  card.append(heading,el('p','stage-summary',stage.summary || 'Review the saved input and prepare this stage when its dependencies are ready.'));
  if (stageIsInProgress(stage,entry) && !stage.job?.execution) {
    const pending = el('p','stage-running-notice');
    pending.setAttribute('role','status');
    pending.append(el('span','stage-progress-spinner'),document.createTextNode('Stage request in progress. Waiting for a validated result.'));
    card.append(pending);
  }
  if (stage.dependsOn?.length) {
    const deps = el('div','stage-dependencies');
    deps.append(el('span','','Uses'));
    for (const id of stage.dependsOn) {
      const parent = workflow.stages.find(s => s.id === id);
      const a = el('a','',parent?.title || humanize(id));
      a.href = stageLink(item.id,id);
      deps.append(a);
    }
    card.append(deps);
  }
  if (stage.issues?.length) {
    const issues = el('div','stage-issues');
    for (const issue of stage.issues.slice(0,2)) issues.append(el('p','',issue));
    if (stage.issues.length > 2) {
      const remaining = el('details','stage-other-issues');
      remaining.append(el('summary','','Show ' + (stage.issues.length - 2) + ' more requirements'));
      for (const issue of stage.issues.slice(2)) remaining.append(el('p','',issue));
      issues.append(remaining);
    }
    card.append(issues);
  }
  if (entry.error) {
    const error = el('p','error-message',entry.error);
    error.setAttribute('role','alert');
    card.append(error);
  }
  if (entry.message) {
    const feedback = el('p','stage-feedback',entry.message);
    feedback.setAttribute('role','status');
    card.append(feedback);
  }
  if (stage.job) card.append(stageJob(item,stage,entry,holder));
  const draft = stageDraft(item,stage);
  if (typeof stageReviewTables === 'function') {
    const tables = stageReviewTables(item,stage,draft);
    if (tables) card.append(tables);
  }
  if (stage.forecast) card.append(forecastChoices(item,stage,draft));
  card.append(reviewForm(item,stage,entry,holder));
  const artifacts = el('div','stage-artifacts');
  artifacts.append(stageArtifact(item,stage,'input'),stageArtifact(item,stage,'output'));
  card.append(artifacts);
  const files = stageFiles(item,stage);
  if (files) card.append(files);
  if (stage.documents?.length) card.append(stageDocuments(item,stage));
  if (stage.review?.history?.length) {
    const history = el('details','stage-review-history');
    history.append(el('summary','','Previous reviews'));
    for (const review of stage.review.history.slice().reverse()) {
      const article = el('article');
      article.append(el('strong','',review.action ? humanize(review.action) : 'Saved review'));
      if (review.at || review.created_at) article.append(el('small','',fmtDate(review.at || review.created_at)));
      if (review.comment) article.append(el('p','',review.comment));
      history.append(article);
    }
    card.append(history);
  }
  if (entry.busy) for (const control of card.querySelectorAll('input,textarea,select,button')) control.disabled = true;
  detail.append(card);
  layout.append(detail);
  holder.append(layout);
}
function stages(item) {
  const holder = el('div','workflow-view');
  holder.dataset.record = item.id;
  const entry = workflowState(item);
  if (!entry.snapshot) holder.append(el('p','loading','Loading stage inputs and outputs…'));
  queueMicrotask(() => loadStages(item,holder));
  return holder;
}

function renderConversation(stream, messages, item, input) {
  stream.replaceChildren();
  if (!messages.length) {
    const empty = el('div','chat-empty');
    empty.append(el('strong','','Ask about this run'));
    const prompts = el('div','suggestions');
    for (const label of ['Summarize this run','What evidence is missing?','Show the source files']) {
      const btn = el('button','',label);
      btn.type = 'button';
      btn.addEventListener('click', () => {
        input.value = label;
        chatDrafts.set(item.id,label);
        input.focus();
      });
      prompts.append(btn);
    }
    empty.append(prompts);
    stream.append(empty);
  }
  for (const msg of messages) {
    const block = el('article','message');
    block.append(el('small','',msg.role === 'user' ? 'You' : 'Research assistant'),el('p','',msg.content));
    stream.append(block);
  }
  stream.scrollTop = stream.scrollHeight;
}
function chat(item) {
  const holder = el('section','card chat-card');
  const header = el('div','chat-header');
  header.append(el('h2','panel-title','Research chat'));
  const label = el('label','mode-label','Answer with');
  const select = el('select');
  const local = el('option','','Saved data');
  local.value = 'local';
  select.append(local);
  if (state.chatAvailable) {
    const codex = el('option','','Codex');
    codex.value = 'codex';
    select.append(codex);
  }
  select.value = chatModes.get(item.id) === 'codex' && state.chatAvailable ? 'codex' : 'local';
  label.append(select);
  header.append(label);
  const stream = el('div','chat-stream');
  stream.setAttribute('aria-label','Conversation');
  stream.tabIndex = 0;
  const form = el('form','chat-compose');
  const note = el('p','chat-note');
  const updateModeText = () => {
    note.textContent = select.value === 'codex'
      ? 'Sends your question, recent messages and this record to your Codex account.'
      : 'Answers use this saved record. No model tokens are used.';
  };
  updateModeText();
  select.addEventListener('change', () => { chatModes.set(item.id,select.value); updateModeText(); });
  const row = el('div','composer-row');
  const input = el('textarea');
  input.setAttribute('aria-label','Your research question');
  input.placeholder = 'Ask about ' + item.ticker + '…';
  input.maxLength = 4000;
  input.rows = 1;
  input.value = chatDrafts.get(item.id) || '';
  input.addEventListener('input',() => chatDrafts.set(item.id,input.value));
  input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !chatPending.has(item.id)) { e.preventDefault(); form.requestSubmit(); }
  });
  const submit = el('button','primary');
  submit.type = 'submit';
  submit.append(icon('send'));
  submit.title = 'Send message';
  submit.setAttribute('aria-label','Send message');
  const live = el('p','chat-note');
  live.setAttribute('role','status');
  const errBox = el('p','error-message',chatErrors.get(item.id) || '');
  errBox.setAttribute('role','alert');
  const setBusy = () => {
    const busy = chatPending.has(item.id);
    submit.disabled = busy;
    select.disabled = busy;
    input.readOnly = busy;
    live.textContent = busy ? 'Waiting for a reply…' : '';
  };
  setBusy();
  row.append(input,submit);
  form.append(note,row,live,errBox);
  holder.append(header,stream,form);
  const existing = messagesByRecord.get(item.id);
  if (existing) renderConversation(stream,existing,item,input);
  else stream.append(el('p','muted','Loading conversation…'));
  const version = (chatVersions.get(item.id) || 0);
  if (!chatPending.has(item.id)) {
    api('api/chat?' + new URLSearchParams({record:item.id})).then(data => {
      if ((chatVersions.get(item.id) || 0) !== version) return;
      messagesByRecord.set(item.id,data.messages);
      renderConversation(stream,data.messages,item,input);
    }).catch(err => { stream.replaceChildren(el('p','error-message',err.message)); });
  }
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || chatPending.has(item.id)) return;
    chatPending.add(item.id);
    chatVersions.set(item.id,(chatVersions.get(item.id) || 0) + 1);
    chatErrors.delete(item.id);
    errBox.textContent = '';
    setBusy();
    try {
      const data = await api('api/chat',{record:item.id,message:text,use_agent:select.value === 'codex'});
      messagesByRecord.set(item.id,data.messages);
      chatDrafts.delete(item.id);
      input.value = '';
      renderConversation(stream,data.messages,item,input);
      say('Research reply received.');
    } catch (err) {
      chatErrors.set(item.id,err.message);
      errBox.textContent = err.message;
    } finally {
      chatPending.delete(item.id);
      chatVersions.set(item.id,(chatVersions.get(item.id) || 0) + 1);
      setBusy();
      if (!holder.isConnected && state.selected === item.id && state.tab === 'chat') render();
      else if (holder.isConnected) input.focus();
    }
  });
  return holder;
}
function render() {
  const root = $('workspace');
  root.querySelector('.workflow-view')?.stageFlowObserver?.disconnect();
  root.replaceChildren();
  root.setAttribute('aria-busy','false');
  const item = selected();
  historyList();
  updateBreadcrumbs(item);
  if (!item) {
    const empty = el('div','card empty');
    const start = linkedText(el('button','primary'),'plus','New estimation');
    start.addEventListener('click',openDialog);
    empty.append(el('h1','','Estimation workspace'),el('p','','Enter a ticker to start your first research request.'),start);
    root.append(empty);
    document.title = 'Valuation Desk · Cohilo';
    return;
  }
  root.append(identity(item),tabList(item));
  root.append(state.tab === 'stages' ? stages(item) : state.tab === 'chat' ? chat(item) : state.tab === 'evidence' ? evidence(item) : overview(item));
  document.title = item.ticker + ' · ' + (item.title || 'Research') + ' | Valuation Desk · Cohilo';
}
function selectFromLocation() {
  const query = new URLSearchParams(location.hash.slice(1));
  const id = query.get('run');
  const match = state.records.find(r => r.id === id) || state.records[0];
  state.selected = match?.id || '';
  state.tab = Object.hasOwn(tabs,query.get('view')) ? query.get('view') : 'overview';
  const target = state.tab === 'stages' && query.get('stage')
    ? stageLink(match?.id || '',query.get('stage')) : hashFor(match?.id || '',state.tab);
  if (match && location.hash !== target) {
    window.history.replaceState(null,'',target);
  }
  render();
}
function replaceRecord(item) {
  state.records = [item,...state.records.filter(r => r.id !== item.id)].sort((a,b) => String(b.date).localeCompare(String(a.date)));
}
function showLoadError(message) {
  const holder = el('section','card empty');
  holder.append(el('h1','','Workspace unavailable'),el('p','',message));
  const btn = el('button','secondary','Try again');
  btn.addEventListener('click', () => refresh(true));
  holder.append(btn);
  $('workspace').replaceChildren(holder);
  $('workspace').setAttribute('aria-busy','false');
}
async function refresh(first = false) {
  if (refreshRunning) return;
  refreshRunning = true;
  try {
    const data = await api('api/workspace');
    const old = JSON.stringify(selected());
    const dispatchMode = data.dispatchMode || (data.dispatchAvailable ? 'linked' : 'manual');
    const optionsChanged = state.chatAvailable !== !!data.chatAvailable || state.dispatchAvailable !== !!data.dispatchAvailable || state.dispatchMode !== dispatchMode;
    state.records = data.records;
    state.chatAvailable = !!data.chatAvailable;
    state.dispatchAvailable = !!data.dispatchAvailable;
    state.dispatchMode = dispatchMode;
    if (first || !loaded || !selected()) selectFromLocation();
    else if (!['chat','stages'].includes(state.tab) && (old !== JSON.stringify(selected()) || optionsChanged)) render();
    else {
      historyList();
      if (['chat','stages'].includes(state.tab) && old !== JSON.stringify(selected())) {
        document.querySelector('.identity')?.replaceWith(identity(selected()));
        updateBreadcrumbs(selected());
        document.title = selected().ticker + ' · ' + selected().title + ' | Valuation Desk · Cohilo';
      }
      if (state.tab === 'stages' && optionsChanged) {
        const holder = document.querySelector('.workflow-view');
        if (holder) refreshStageView(selected(),holder);
      }
    }
    loaded = true;
  } catch (err) {
    if (!loaded) showLoadError(err.message);
    else say('Workspace refresh failed. ' + err.message);
  } finally { refreshRunning = false; }
}
$('new-request').addEventListener('click',openDialog);
$('close-dialog').addEventListener('click',() => $('request-dialog').close());
$('request-dialog').addEventListener('click',e => { if (e.target === $('request-dialog')) {
  const rect = $('request-dialog').getBoundingClientRect();
  if (e.clientX < rect.left || e.clientX > rect.right || e.clientY < rect.top || e.clientY > rect.bottom) $('request-dialog').close();
} });
$('request-form').addEventListener('submit',async e => {
  e.preventDefault();
  const field = $('ticker');
  const ticker = field.value.trim().toUpperCase();
  const submit = $('submit-request');
  if (submit.disabled) return;
  if (!/^[A-Z0-9][A-Z0-9.\-^=]{0,19}$/.test(ticker)) {
    $('request-error').textContent = 'Enter a ticker of up to 20 characters, such as MU or BRK.B.';
    $('request-error').hidden = false;
    field.focus();
    return;
  }
  submit.disabled = true;
  const errBox = $('request-error');
  errBox.hidden = true;
  try {
    const data = await api('api/requests',{ticker});
    replaceRecord(data.record);
    $('history-search').value = '';
    $('request-dialog').close();
    closeMenu();
    location.hash = hashFor(data.record.id,'stages');
    say('Research request created for ' + ticker + '.');
  } catch (err) {
    errBox.textContent = err.message;
    errBox.hidden = false;
    field.focus();
  } finally { submit.disabled = false; }
});
$('history-search').addEventListener('input',historyList);
$('open-menu').addEventListener('click',() => {
  document.body.classList.add('menu-open');
  $('shade').hidden = false;
  $('open-menu').setAttribute('aria-expanded','true');
  $('history-search').focus();
});
$('close-menu').addEventListener('click',() => closeMenu(true));
$('shade').addEventListener('click',() => closeMenu(true));
document.addEventListener('keydown',e => {
  if (e.key === 'Escape' && document.body.classList.contains('menu-open')) closeMenu(true);
  if (e.key === 'Tab' && document.body.classList.contains('menu-open')) {
    const controls = [...$('sidebar').querySelectorAll('a[href],button,input')].filter(node => node.getClientRects().length);
    const first = controls[0], last = controls.at(-1);
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last?.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first?.focus(); }
  }
});
window.matchMedia('(max-width:1024px)').addEventListener('change', e => { if (!e.matches) closeMenu(); });
window.addEventListener('hashchange',() => {
  const previous = state.selected;
  selectFromLocation();
  if (previous === state.selected) {
    document.querySelector('.tab.active')?.focus({preventScroll:true});
  } else {
    $('main').focus({preventScroll:true});
    window.scrollTo(0,0);
  }
});
window.addEventListener('focus',() => {
  if (loaded) refresh();
  pollCurrentStages();
});
document.addEventListener('visibilitychange',() => {
  if (document.visibilityState === 'visible') { refresh(); pollCurrentStages(); }
});
window.setInterval(pollCurrentStages,5000);
window.setInterval(() => {
  if (document.visibilityState === 'visible') refresh();
},15000);
refresh(true);
