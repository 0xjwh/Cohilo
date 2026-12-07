import {targetValue, equityMix, validatedDraft, legacyKey, downloadDraft} from './model.mjs';
export {targetValue, equityMix, validatedDraft};

const ICONS = {equity: 'chart', crypto: 'coin', cash: 'cash', real_estate: 'home', debt: 'debt'};
const LABELS = {equity: 'Equities', crypto: 'Crypto', cash: 'Cash', real_estate: 'Property', debt: 'Liabilities'};
const ORDER = ['equity', 'crypto', 'cash', 'real_estate', 'debt'];
const ISSUE_TITLES = {
  mixed_currency_total: 'Choose currencies before consolidating',
  property_omitted: 'Decide how property belongs in the total',
  fixed_fx: 'Review the workbook exchange rate',
  quote_date_missing: 'Prices have no recorded quote date',
  empty_planning: 'Future years are ready for your inputs',
  future_equity_fx: 'Future equity totals use a different formula',
  property_ownership_missing: 'Confirm the ownership share',
  liability_details_missing: 'Add liability currencies and repayment details',
  no_cost_basis: 'Performance needs cost and transaction records',
};
const isNumber = value => typeof value === 'number' && Number.isFinite(value);
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number = (value, decimals = 2) => isNumber(value) ? new Intl.NumberFormat('en-GB', {minimumFractionDigits: decimals, maximumFractionDigits: decimals}).format(value) : '—';
const units = value => isNumber(value) ? new Intl.NumberFormat('en-GB', {maximumFractionDigits: 6}).format(value) : '—';
const icon = name => `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`;
const currencyText = (currency, inferred = false) => currency ? `${currency}${inferred ? ' · inferred' : ''}` : 'Currency not set';
const currencyInferred = row => row.currency_status?.startsWith('inferred_') || false;
const money = (value, currency, inferred = false) => `<span class="money${isNumber(value) && value < 0 ? ' negative' : ''}">${number(value)}<small>${escapeHTML(currencyText(currency, inferred))}</small></span>`;
const groupLabel = group => LABELS[group.id] || group.label;
const orderedGroups = snapshot => [...snapshot.groups].sort((a,b) => ORDER.indexOf(a.id) - ORDER.indexOf(b.id));

async function start() {
  const app = document.querySelector('#app');
  if (location.protocol === 'file:') return;
  app.setAttribute('aria-busy','true');
  app.innerHTML='<div class="empty">Reading your portfolio snapshot…</div>';
  const state = {view:'overview', filter:'all', query:'', sort:'source', year:2026, snapshot:null, draft:{}, savedDraft:{}, storageKey:null, dirty:false};
  let toastTimer;
  const rows = () => orderedGroups(state.snapshot).flatMap(group => group.rows);
  const findRow = id => rows().find(row => row.id === id);
  const announce = message => {
    clearTimeout(toastTimer);
    const toast = document.querySelector('#toast');
    toast.textContent = message;
    toast.hidden = false;
    toastTimer = setTimeout(() => { toast.hidden = true; }, 3800);
  };
  const yearCount = year => rows().filter(row => targetValue(row, state.draft[year]?.[row.id]) !== null).length;
  function assetMark(row) {
    const text = row.asset_class === 'equity' ? row.label.slice(0,2) : null;
    return `<span class="asset-mark">${text ? escapeHTML(text) : icon(ICONS[row.asset_class])}</span>`;
  }
  function filters() {
    return `<div class="filters" aria-label="Filter by asset class"><button class="filter" data-filter="all" aria-pressed="${state.filter === 'all'}">All assets<span>${rows().length}</span></button>${orderedGroups(state.snapshot).map(group => `<button class="filter" data-filter="${escapeHTML(group.id)}" aria-pressed="${state.filter === group.id}">${escapeHTML(groupLabel(group))}<span>${group.rows.length}</span></button>`).join('')}</div>`;
  }
  function renderOverview() {
    const groups = orderedGroups(state.snapshot);
    const mix = equityMix(state.snapshot);
    const fx = state.snapshot.source_fx_rates?.find(rate => rate.from_currency === 'USD' && rate.to_currency === 'GBP');
    app.innerHTML = `<div class="summary-top"><h2 class="section-title">Portfolio snapshot</h2><p class="section-caption">Saved subtotals in their source currencies</p></div>
      <div class="metric-grid">${groups.map(group => {
        const total = group.original_total;
        const note = group.id === 'equity' ? `GBP inferred · workbook FX ${number(fx?.rate)}` : group.id === 'crypto' ? 'USD · saved subtotal' : 'Currency not set';
        return `<button type="button" class="metric-card ${escapeHTML(group.id)}" data-category="${escapeHTML(group.id)}" aria-label="View ${escapeHTML(groupLabel(group))}"><span class="metric-head">${icon(ICONS[group.id])}${escapeHTML(groupLabel(group))}</span><div class="metric-value">${number(total.value,0)}</div><span class="metric-note">${note}</span></button>`;
      }).join('')}</div>
      <div class="review-strip">${icon('info')}<p><strong>A few inputs need a closer look.</strong> Currencies and property inclusion need confirmation before a combined total.</p><button class="text-button" data-view="source">Review source</button></div>
      <div class="overview-layout"><section class="panel holdings-panel" aria-labelledby="holdings-heading"><div class="panel-head"><div><h2 class="section-title" id="holdings-heading">Holdings &amp; balances <span class="count" id="visible-count"></span></h2><p class="section-caption">Select an entry to inspect its source.</p></div><label class="search">${icon('search')}<input type="search" id="search" placeholder="Find an asset…" aria-label="Search assets" value="${escapeHTML(state.query)}"></label></div>
      ${filters()}<div id="holdings-results"></div></section>
      <aside class="sidebar"><section class="net-card"><div class="net-heading"><span class="eyebrow">Net worth</span>${icon('grid')}</div><div class="net-value">Not consolidated</div><p>The workbook combines different currencies and leaves property out of its total.</p><button class="button" data-view="source">Review the starting figures</button></section>
      <section class="panel"><div class="panel-head"><div><h2 class="section-title">Equity mix</h2><p class="section-caption">Using the workbook’s conversion</p></div></div><div class="mix-body">${mix.length ? mix.map(row => `<div class="mix-row"><div class="mix-line"><span>${escapeHTML(row.label)}</span><span>${number(row.weight*100,1)}%</span></div><div class="bar-track"><svg viewBox="0 0 100 6" preserveAspectRatio="none" aria-hidden="true"><rect x="0" y="0" width="${row.weight*100}" height="6" rx="3"/></svg></div></div>`).join('') : '<p class="section-caption">Allocation unavailable until currency inputs are complete.</p>'}<p class="mini-note">US holdings use the source’s fixed ${number(fx?.rate)} rate. This is an equity-only breakdown.</p></div></section>
      <section class="plan-promo">${icon('calendar')}<h2 class="section-title">Look ahead to 2033</h2><p>Keep your current holdings in view while you sketch next year’s quantities and prices.</p><button class="text-button" data-view="plan">Open annual plan</button></section></aside></div>`;
    renderHoldings();
    document.querySelector('#search').addEventListener('input', event => {state.query = event.target.value; renderHoldings();});
  }
  function renderHoldings() {
    const query = state.query.trim().toLocaleLowerCase();
    let visible = rows().filter(row => (state.filter === 'all' || row.asset_class === state.filter) && `${row.label} ${LABELS[row.asset_class]} ${row.source.sheet}`.toLocaleLowerCase().includes(query));
    if (state.sort === 'name') visible.sort((a,b) => a.label.localeCompare(b.label));
    document.querySelector('#visible-count').textContent = visible.length;
    document.querySelectorAll('[data-filter]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.filter === state.filter)));
    document.querySelector('#holdings-results').innerHTML = `<div class="table-wrap"><table class="holdings-table"><thead><tr><th scope="col">Asset / account</th><th scope="col">Units</th><th scope="col">Unit price</th><th scope="col">Saved value</th></tr></thead><tbody>${visible.map(row => `<tr class="${escapeHTML(row.asset_class)}"><td><button class="asset-name" data-row="${escapeHTML(row.id)}">${assetMark(row)}<span><strong>${escapeHTML(row.label)}</strong><small>${escapeHTML(LABELS[row.asset_class])}</small></span></button></td><td>${units(row.quantity)}</td><td>${money(row.unit_price,row.price_currency,currencyInferred(row))}</td><td>${money(row.value,row.value_currency,currencyInferred(row))}</td></tr>`).join('')}</tbody></table></div>${visible.length ? '' : '<p class="no-holdings">No matching assets. Try another name or asset class.</p>'}<div class="panel-head source-hint"><span>Saved workbook values. No cost basis or performance history supplied.</span><label class="sort-control">Order <select id="sort"><option value="source"${state.sort==='source'?' selected':''}>Workbook</option><option value="name"${state.sort==='name'?' selected':''}>Asset name</option></select></label></div>`;
    document.querySelector('#sort').addEventListener('change', event => {state.sort=event.target.value; renderHoldings();});
  }
  function sourceMeta() {
    const source = state.snapshot.source;
    return `<section class="panel source-card"><h2 class="section-title">Your original workbook</h2><dl><dt>File</dt><dd>${escapeHTML(source.filename)}</dd><dt>Imported</dt><dd>${escapeHTML(source.imported_date)}</dd><dt>Price date</dt><dd>Not supplied</dd><dt>Contents</dt><dd>${rows().length} entries across ${state.snapshot.groups.length} asset groups</dd><dt>Working currency</dt><dd>Not confirmed</dd><dt>Source fingerprint</dt><dd class="hash">${escapeHTML(source.sha256)}</dd></dl></section>`;
  }
  function originalSummary() {
    return `<section class="panel original-totals"><div class="panel-head"><h2 class="section-title">Original summary</h2></div><p class="section-caption">Preserved as written. These mixed-currency figures are not a verified net-worth calculation.</p><div class="table-wrap"><table><thead><tr><th scope="col">Source label</th><th scope="col">Saved value</th></tr></thead><tbody>${state.snapshot.original_summary.map(row => `<tr><td>${escapeHTML(row.label)}<div class="refs">${escapeHTML(row.sheet)}!${escapeHTML(row.cell)}</div></td><td>${number(row.value)}</td></tr>`).join('')}</tbody></table></div></section>`;
  }
  function renderSource() {
    app.innerHTML = `<p class="source-intro">The workbook is the starting point. These notes explain which figures can be shown directly and which need your input before they can be combined.</p><div class="source-layout"><section class="panel"><div class="panel-head"><div><h2 class="section-title">Source notes</h2><p class="section-caption">Original values and formulas are preserved.</p></div></div><div class="source-list">${state.snapshot.issues.map(issue => `<article class="source-item ${issue.severity === 'information' ? 'info' : ''}"><span class="issue-mark">${icon('info')}</span><div><h3>${escapeHTML(ISSUE_TITLES[issue.id] || issue.title || issue.id)}</h3><p>${escapeHTML(issue.message || issue.detail)}</p>${issue.source_cells?.length ? `<div class="refs">${issue.source_cells.map(escapeHTML).join(' · ')}</div>` : ''}</div></article>`).join('')}</div></section><aside class="source-sidebar">${sourceMeta()}${originalSummary()}</aside></div>`;
  }
  function renderPlan() {
    app.innerHTML = `<div class="year-strip" aria-label="Planning year">${state.snapshot.planningYears.map(year => `<button class="year-button" data-year="${year}" aria-pressed="${state.year===year}"><strong>${year}</strong><small>${yearCount(year) ? `${yearCount(year)} entries planned` : 'Not planned'}</small></button>`).join('')}</div>
      <div class="plan-heading"><div><h2>${state.year} annual plan</h2><p>Set quantities and unit prices in each asset’s source currency.</p></div><span class="plan-save-state" id="save-state">${state.dirty ? 'Unsaved changes' : 'Drafts saved only in this browser'}</span></div>
      <div class="plan-disclaimer">These are your planning inputs. Values stay in their own currencies; no exchange rate or growth forecast is applied. Empty inputs remain unplanned.</div>
      <form id="plan-form"><section class="panel"><div class="table-wrap"><table class="plan-table"><thead><tr><th scope="col">Asset / account</th><th scope="col">Current units</th><th scope="col">Planned units</th><th scope="col">Expected unit price</th><th scope="col">Planned value</th></tr></thead><tbody>${orderedGroups(state.snapshot).map(group => `<tr class="group-heading"><td colspan="5">${escapeHTML(groupLabel(group))}<small>${group.rows.length} ${group.rows.length===1?'entry':'entries'}</small></td></tr>${group.rows.map(row => {
        const entry=state.draft[state.year]?.[row.id] || {};
        return `<tr class="${escapeHTML(row.asset_class)}"><td><span class="asset-name">${assetMark(row)}<span><strong>${escapeHTML(row.label)}</strong><small>${escapeHTML(currencyText(row.price_currency,currencyInferred(row)))}</small></span></span></td><td>${units(row.quantity)}</td><td><input type="number" step="any" min="0" max="1000000000000000" inputmode="decimal" data-plan-row="${escapeHTML(row.id)}" data-field="quantity" aria-label="${escapeHTML(row.label)} planned units in ${state.year}" value="${entry.quantity ?? ''}" placeholder="Not set"></td><td><input type="number" step="any" ${row.asset_class==='debt'?'max="0" min="-1000000000000000"':'min="0" max="1000000000000000"'} inputmode="decimal" data-plan-row="${escapeHTML(row.id)}" data-field="unit_price" aria-label="${escapeHTML(row.label)} expected unit price in ${state.year}" value="${entry.unit_price ?? ''}" placeholder="Not set"><span class="currency-label">${row.price_currency==='GBX'?'GBX (pence)':row.asset_class==='debt'?'Negative balance or zero':escapeHTML(row.price_currency || 'Currency not set')}</span></td><td class="target" data-target="${escapeHTML(row.id)}">${planValue(row,entry)}</td></tr>`;
      }).join('')}`).join('')}</tbody></table></div></section><div class="plan-actions"><p><strong id="plan-count">${yearCount(state.year)}</strong> of ${rows().length} entries planned.<br>Drafts stay in this browser. Saving does not change your workbook.</p><div class="buttons"><button type="button" class="button secondary" id="export-plan">Export draft</button><button type="button" class="button secondary" id="revert-plan">Revert unsaved changes</button><button type="submit" class="button primary">${icon('check')}Save draft</button></div></div></form>`;
    document.querySelector('#plan-form').addEventListener('input', event => {
      const input=event.target;
      const id=input.dataset.planRow;
      if (!id) return;
      const row=findRow(id);
      state.draft[state.year] ??= {};
      state.draft[state.year][id] ??= {quantity:null,unit_price:null};
      state.draft[state.year][id][input.dataset.field]=input.value.trim()===''?null:input.valueAsNumber;
      state.dirty=true;
      document.querySelector(`[data-target="${id}"]`).innerHTML=planValue(row,state.draft[state.year][id]);
      document.querySelector('#plan-count').textContent=yearCount(state.year);
      document.querySelector('#save-state').textContent='Unsaved changes';
      const yearButton=document.querySelector(`[data-year="${state.year}"] small`);
      yearButton.textContent=yearCount(state.year)?`${yearCount(state.year)} entries planned`:'Not planned';
    });
    document.querySelector('#plan-form').addEventListener('submit', event => {
      event.preventDefault();
      try {
        const clean=validatedDraft(state.draft,state.snapshot);
        localStorage.setItem(state.storageKey,JSON.stringify(clean));
        state.draft=clean;
        state.savedDraft=structuredClone(clean);
        state.dirty=false;
        document.querySelector('#save-state').textContent='Draft saved in this browser';
        announce('Planning draft saved. Your original workbook is unchanged.');
      } catch {announce('Could not save this draft. Browser storage may be unavailable.');}
    });
    document.querySelector('#export-plan').addEventListener('click', () => {
      if (document.querySelector('#plan-form').reportValidity()) downloadDraft(state.snapshot, state.draft);
    });
    document.querySelector('#revert-plan').addEventListener('click', () => {state.draft=structuredClone(state.savedDraft); state.dirty=false; renderPlan(); announce('Unsaved planning changes reverted.');});
  }
  function planValue(row, entry) {
    const value=targetValue(row,entry);
    return value===null ? '<span class="unplanned">Not planned</span>' : money(value,row.value_currency,currencyInferred(row));
  }
  function showRow(id) {
    const row=findRow(id);
    if (!row) return;
    document.querySelector('#detail-category').textContent=LABELS[row.asset_class];
    document.querySelector('#detail-content').innerHTML=`<h2 id="detail-title">${escapeHTML(row.label)}</h2><p class="section-caption">${escapeHTML(row.source.sheet)} · row ${row.source.row}</p><div class="detail-value">${number(row.value)} <small>${escapeHTML(row.value_currency || '')}</small></div><p class="section-caption">Saved position value</p><dl class="detail-grid"><div><dt>Units</dt><dd>${units(row.quantity)}</dd></div><div><dt>Unit price</dt><dd>${number(row.unit_price)} ${escapeHTML(row.price_currency || '')}</dd></div><div><dt>Currency</dt><dd>${escapeHTML(currencyText(row.value_currency,currencyInferred(row)))}</dd></div><div><dt>Quote date</dt><dd>Not supplied</dd></div><div><dt>Source value</dt><dd>${escapeHTML(row.source.sheet)}!${escapeHTML(row.source.cells.value)}</dd></div><div><dt>Future plan</dt><dd>${state.snapshot.planningYears.filter(year => targetValue(row,state.draft[year]?.[id])!==null).length} years entered</dd></div></dl><p class="detail-note">${escapeHTML(row.currency_basis)}${row.price_currency==='GBX'?' London unit prices are in pence; position values are in pounds.':''}</p><details><summary>Inspect original formulas</summary>${Object.entries(row.formulas || {}).length ? Object.entries(row.formulas).map(([name,formula]) => `<p class="section-caption">${name==='unit_price'?'Unit price':'Position value'}</p><code class="formula">=${escapeHTML(formula)}</code>`).join('') : '<p class="section-caption">This row contains saved values rather than formulas.</p>'}<p class="section-caption">Source formulas are displayed as evidence. They are not executed by this view.</p></details>`;
    document.querySelector('#detail').showModal();
  }
  function showSourceDialog() {
    if (!state.snapshot?.source) return;
    document.querySelector('#detail-category').textContent='Workbook source';
    document.querySelector('#detail-content').innerHTML=`<h2 id="detail-title">${escapeHTML(state.snapshot.source.filename)}</h2><p class="section-caption">Imported ${escapeHTML(state.snapshot.source.imported_date)}</p><dl class="detail-grid"><div><dt>Source sheets</dt><dd>Total, Crypto, Equity, Cash, Real Estate, Debt</dd></div><div><dt>Entries</dt><dd>${rows().length}</dd></div><div><dt>Source access</dt><dd>Read-only copy</dd></div><div><dt>Quotes</dt><dd>Saved values; no timestamp</dd></div></dl><p class="detail-note">The original workbook is preserved. Annual-plan changes are separate drafts saved in this browser.</p><details><summary>Source fingerprint</summary><code class="formula">${escapeHTML(state.snapshot.source.sha256)}</code></details>`;
    document.querySelector('#detail').showModal();
  }
  function render() {
    document.querySelectorAll('.view-tabs [data-view]').forEach(button => {if(button.dataset.view===state.view)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');});
    app.setAttribute('aria-busy','false');
    if (state.view==='overview')renderOverview(); else if(state.view==='plan')renderPlan(); else renderSource();
  }
  document.querySelector('main').addEventListener('click',event=>{
    const button=event.target.closest('button');
    if (!button || !state.snapshot) return;
    if (state.view === 'plan' && (button.dataset.view || button.dataset.year) && !document.querySelector('#plan-form').reportValidity()) return;
    if (button.dataset.view) {state.view=button.dataset.view; render();}
    if (button.dataset.filter) {state.filter=button.dataset.filter; renderHoldings();}
    if (button.dataset.category) {state.filter=button.dataset.category; renderHoldings(); document.querySelector('#holdings-heading').scrollIntoView({behavior:'smooth',block:'center'});}
    if (button.dataset.row)showRow(button.dataset.row);
    if (button.dataset.year) {state.year=Number(button.dataset.year); renderPlan();}
  });
  document.querySelector('#source-button').addEventListener('click',showSourceDialog);
  document.querySelector('#close-detail').addEventListener('click',()=>document.querySelector('#detail').close());
  document.querySelector('#detail').addEventListener('click',event=>{if(event.target.id==='detail')event.target.close();});
  window.addEventListener('beforeunload',event=>{if(state.dirty){event.preventDefault();event.returnValue='';}});
  try {
    const response=await fetch('api/portfolio',{headers:{Accept:'application/json'},signal:AbortSignal.timeout(10000)});
    if(!response.ok)throw new Error('Could not load the saved portfolio.');
    const snapshot=await response.json();
    if(snapshot.status==='empty' || !snapshot.source || !snapshot.groups?.length) {
      app.innerHTML='<div class="panel empty"><h2 class="section-title">No portfolio snapshot yet</h2><p>Import a workbook snapshot to start your portfolio.</p></div>';
      app.setAttribute('aria-busy','false');
      return;
    }
    if(!Array.isArray(snapshot.planningYears) || snapshot.groups.some(group=>!Array.isArray(group.rows)))throw new Error('The saved portfolio format is incomplete.');
    state.snapshot=snapshot;
    state.year=snapshot.planningYears[0];
    state.storageKey=legacyKey(snapshot.source.sha256);
    try {state.draft=validatedDraft(JSON.parse(localStorage.getItem(state.storageKey)||'{}'),snapshot);} catch {state.draft={};}
    state.savedDraft=structuredClone(state.draft);
    document.querySelector('#source-name').textContent=snapshot.source.filename;
    document.querySelector('#import-date').textContent=`Imported ${new Intl.DateTimeFormat('en-GB',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}).format(new Date(snapshot.source.imported_date+'T00:00:00Z'))}`;
    document.querySelector('#issue-count').textContent=snapshot.issues.length;
    document.querySelectorAll('#source-button, .view-tabs button').forEach(button=>{button.disabled=false;});
    render();
  } catch(error) {
    const message=error.name==='TimeoutError'?'The local workspace did not respond within 10 seconds.':error.message;
    app.innerHTML=`<div class="panel empty error"><h2 class="section-title">Portfolio unavailable</h2><p>${escapeHTML(message)}</p><p>Keep the Cohilo window running, then reload this page.</p></div>`;
    app.setAttribute('aria-busy','false');
  }
}

if (typeof document !== 'undefined') start();
