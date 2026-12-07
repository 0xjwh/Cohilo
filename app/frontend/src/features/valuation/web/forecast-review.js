'use strict';

// This view selects saved observations and records user proposals. It never
// estimates, normalizes, averages or refreshes financial figures.
function forecastReviewKey(period, metric) {
  return 'forecast:' + period + ':' + metric;
}
function forecastReviewOverrides(draft) {
  if (typeof readReviewValues === 'function') return readReviewValues(draft);
  const value = JSON.parse(draft.customization || '{}');
  if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('Input changes must be a JSON object.');
  return value.review_values || {};
}
function forecastReviewWrite(draft, key, value) {
  if (typeof writeReviewValue === 'function') return writeReviewValue(draft,key,value);
  const changes = JSON.parse(draft.customization || '{}');
  if (!changes || Array.isArray(changes) || typeof changes !== 'object') throw new Error('Finish the JSON input changes before choosing a figure.');
  const values = {...(changes.review_values || {})};
  if (value === null) delete values[key];
  else values[key] = value;
  if (Object.keys(values).length) changes.review_values = values;
  else delete changes.review_values;
  draft.customization = JSON.stringify(changes,null,2);
  draft.dirty = true;
}
function forecastReviewNumber(raw, metric) {
  const text = String(raw).trim();
  if (!/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(text)) return {error:'Enter a number without currency signs or commas.'};
  const value = Number(text);
  if (!Number.isFinite(value)) return {error:'Enter a finite number.'};
  if (metric === 'revenue' && value < 0) return {error:'Revenue must be zero or greater.'};
  return {value,error:''};
}
function forecastProposalLabel(point) {
  return ({derived:'Agent calculation · proposal',model_forecast:'Model forecast · proposal',
    analyst_assumption:'Analyst assumption · proposal',user_input:'User proposal',user_override:'User proposal'})[point?.origin] || 'Supplied proposal';
}
function forecastPointUnits(point) {
  return [point.currency,point.unit,point.scale != null ? 'source scale ' + point.scale : null].filter(Boolean).join(' · ');
}
function forecastReviewModel(stage) {
  const forecast = stage.forecast || {};
  const envelope = stage.output?.data || {};
  const data = envelope.data || {};
  const rawPoints = new Map((data.points || []).map(point => [point.id,point]));
  const sources = new Map((envelope.sources || []).map(source => [source.id,source]));
  const audits = data.provider_audit || [];
  const providers = new Map();
  for (const row of forecast.providerMatrix || []) providers.set(row.providerId || row.provider,row.provider || row.providerId);
  for (const audit of audits) if (!providers.has(audit.provider_id)) providers.set(audit.provider_id,audit.provider_id);
  const points = (forecast.candidates || []).map(candidate => {
    const raw = rawPoints.get(candidate.id) || {};
    const sourceIds = candidate.sourceIds || raw.source_ids || [];
    const providerIds = candidate.providerIds ? [...candidate.providerIds] : (candidate.providerId ? [candidate.providerId] : audits
      .filter(audit => (audit.accepted_point_ids || []).includes(candidate.id)
        || sourceIds.some(id => (audit.source_ids || []).includes(id))).map(audit => audit.provider_id));
    if (!providerIds.length) {
      const matched = [...providers].find(([id,name]) => id === candidate.provider || name === candidate.provider);
      const id = matched?.[0] || 'source:' + (candidate.provider || 'Unidentified source');
      providerIds.push(id);
      if (!providers.has(id)) providers.set(id,candidate.provider || 'Unidentified source');
    }
    return {...candidate,providerIds,sourceIds,
      numericValue:candidate.numericValue ?? raw.value ?? null,
      currency:candidate.currency ?? raw.currency ?? null,
      unit:candidate.unit ?? raw.unit ?? null,
      scale:candidate.scale ?? raw.scale ?? null,
      observedAt:candidate.observedAt || candidate.asOf || sourceIds.map(id => sources.get(id)?.accessed_at).find(Boolean) || null,
      publicationAt:candidate.publicationAt || sourceIds.map(id => sources.get(id)?.published_at).find(Boolean) || null,
      origin:candidate.origin || raw.origin || 'published_estimate'};
  });
  const suggestions = (forecast.suggestions || []).map(point => {
    const raw = rawPoints.get(point.id) || {};
    return {...point,
      period:point.period || point.period_id || raw.period_id,
      numericValue:point.numericValue ?? raw.value ?? point.value,
      value:point.displayValue || (typeof point.value === 'string' ? point.value : String(point.value ?? 'Unavailable')),
      sourceIds:point.sourceIds || point.source_ids || raw.source_ids || [],
      inputIds:point.inputIds || point.input_ids || raw.input_ids || [],
      formulaId:point.formulaId || point.formula_id || raw.formula_id || null};
  });
  return {periods:forecast.periods || [],points,suggestions,providers:[...providers].map(([id,name]) => ({id,name})),matrix:forecast.providerMatrix || []};
}
function forecastReviewTables(item, stage, draft) {
  const model = forecastReviewModel(stage);
  const section = el('section','forecast-review-tables');
  section.append(sectionHeading('Review forecast figures'));
  section.append(el('p','muted','Compare each provider, choose a figure, or enter your own proposal. The last column shows your current choice. Original inputs and outputs remain in the JSON panels.'));
  section.append(el('p','forecast-review-policy','Manual and calculated figures are labelled proposals. They do not establish published forecast coverage.'));
  draft.selections ||= {};
  draft.reviewTableErrors ||= {};
  draft.reviewTableRaw ||= {};
  draft.reviewTableModes ||= {};
  let overrides;
  try { overrides = forecastReviewOverrides(draft); }
  catch (error) {
    section.append(el('p','error-message','Finish the JSON input changes before choosing figures. ' + error.message));
    return section;
  }
  if (!model.periods.length) {
    section.append(el('p','muted','No future annual periods are available in this stage result yet. Run the forecast stage to populate the review.'));
    return section;
  }
  for (const metric of ['eps','revenue']) {
    const title = metric === 'eps' ? 'Earnings per share (EPS)' : 'Annual revenue';
    const block = el('section','forecast-review-block');
    block.append(el('h3','',title));
    const shell = el('div','forecast-review-scroll review-table-scroll');
    shell.dataset.reviewTableId = 'forecasts:' + metric;
    shell.tabIndex = 0;
    shell.setAttribute('role','region');
    shell.setAttribute('aria-label',title + ' comparison table. Scroll horizontally for all providers.');
    const table = el('table','forecast-review-table');
    const caption = el('caption','sr-only',title + ': provider options, agent options, manual proposal and final review choice.');
    const thead = el('thead');
    const heading = el('tr');
    for (const name of ['Fiscal year / variable',...model.providers.map(provider => provider.name),'Agent / calculated options','Your manual proposal','Final review choice']) {
      const th = el('th','',name);
      th.scope = 'col';
      heading.append(th);
    }
    thead.append(heading);
    const tbody = el('tbody');
    for (const period of model.periods) {
      const year = typeof period === 'string' ? period : period.id;
      const key = forecastReviewKey(year,metric);
      const row = el('tr');
      row.dataset.reviewRow = key;
      const label = el('th','forecast-review-variable',year + ' ' + (metric === 'eps' ? 'EPS' : 'revenue'));
      label.scope = 'row';
      const candidates = model.points.filter(point => point.period === year && point.metric === metric);
      const calculations = model.suggestions.filter(point => point.period === year && point.metric === metric);
      const currencies = [...new Set(candidates.map(point => point.currency).filter(Boolean))];
      const currency = currencies.length === 1 ? currencies[0] : null;
      const unit = (currency || 'Source currency') + (metric === 'eps' ? ' per share' : ' in full currency units');
      label.append(el('small','',unit));
      row.append(label);
      const radioName = ['forecast',item.id,stage.id,year,metric].join('-');
      const radios = [];
      const finalCell = el('td','forecast-review-final');
      const finalValue = el('strong');
      const finalSource = el('small');
      const finalNote = el('p');
      const error = el('p','forecast-review-error');
      error.setAttribute('role','status');
      const manualCell = el('td','forecast-review-manual');
      const manualLabel = el('label','',metric === 'eps' ? 'EPS per share' : 'Full revenue amount');
      const manual = el('input');
      manual.type = 'text';
      manual.inputMode = 'decimal';
      manual.autocomplete = 'off';
      manual.placeholder = metric === 'eps' ? 'e.g. 12.50' : 'e.g. 1000000000';
      manual.setAttribute('aria-label',year + ' manual ' + metric + ' proposal');
      manual.dataset.reviewField = key + ':manual';
      const saved = overrides[key];
      manual.value = Object.hasOwn(draft.reviewTableRaw,key) ? draft.reviewTableRaw[key]
        : saved?.mode === 'manual' ? String(saved.value ?? '') : '';
      const initialPoint = draft.selections[year]?.[metric];
      if (!draft.reviewTableModes[key]) draft.reviewTableModes[key] = saved?.mode || (initialPoint ? 'source' : 'none');
      const mode = () => draft.reviewTableModes[key];
      const clearSource = () => {
        if (draft.selections[year]) {
          delete draft.selections[year][metric];
          if (!Object.keys(draft.selections[year]).length) delete draft.selections[year];
        }
      };
      const currentOverride = () => {
        try { return forecastReviewOverrides(draft)[key]; } catch { return null; }
      };
      const notify = () => { draft.dirty = true; draft.onReviewTablesChange?.(); };
      const update = () => {
        const active = draft.selections[year]?.[metric];
        for (const radio of radios) radio.checked = mode() === 'source' && radio.value === active;
        manual.classList.toggle('is-active',mode() === 'manual');
        error.textContent = draft.reviewTableErrors[key] || '';
        manual.setAttribute('aria-invalid',String(Boolean(draft.reviewTableErrors[key])));
        finalCell.classList.toggle('has-error',Boolean(draft.reviewTableErrors[key]));
        const override = currentOverride();
        const point = candidates.find(candidate => candidate.id === active);
        if (draft.reviewTableErrors[key]) {
          finalValue.textContent = 'Invalid entry'; finalSource.textContent = 'Fix this row before saving'; finalNote.textContent = '';
        } else if (mode() === 'manual' && override?.mode === 'manual') {
          finalValue.textContent = String(override.value); finalSource.textContent = 'User proposal · ' + unit;
          finalNote.textContent = 'Needs agent review; this is not a published estimate.';
        } else if (mode() === 'suggested' && override?.mode === 'suggested') {
          const suggestion = calculations.find(candidate => candidate.id === override.option_id);
          finalValue.textContent = suggestion?.value || String(override.value);
          finalSource.textContent = forecastProposalLabel(suggestion);
          finalNote.textContent = [suggestion?.reason || suggestion?.rationale || 'Retained as an unpublished proposal.',
            suggestion && forecastPointUnits(suggestion)].filter(Boolean).join(' ');
        } else if (point) {
          finalValue.textContent = point.value; finalSource.textContent = point.provider;
          finalNote.textContent = [(point.eligible ? 'Published source selected.' : 'Needs verification before approval. ' + (point.reason || '')),
            forecastPointUnits(point)].filter(Boolean).join(' ');
        } else {
          finalValue.textContent = 'No selection'; finalSource.textContent = 'Choose a source or enter a proposal'; finalNote.textContent = '';
        }
      };
      const chooseSource = point => {
        try {
          forecastReviewWrite(draft,key,null);
          draft.selections[year] ||= {};
          draft.selections[year][metric] = point.id;
          draft.reviewTableModes[key] = 'source';
          delete draft.reviewTableRaw[key]; delete draft.reviewTableErrors[key]; manual.value = '';
        } catch (failure) { draft.reviewTableErrors[key] = failure.message; }
        update(); notify();
      };
      const sourceOption = point => {
        const option = el('label','forecast-review-option' + (point.eligible ? '' : ' needs-verification'));
        const radio = el('input');
        radio.type = 'radio'; radio.name = radioName; radio.value = point.id;
        radio.setAttribute('aria-label',year + ' ' + metric + ' from ' + point.provider + ': ' + point.value);
        radio.addEventListener('change',() => { if (radio.checked) chooseSource(point); });
        radios.push(radio);
        const text = el('span');
        text.append(el('strong','',point.value),el('small','',point.eligible ? 'Published · compatible' : 'Needs verification'));
        if (point.unit || point.currency) text.append(el('small','forecast-review-units',forecastPointUnits(point)));
        option.append(radio,text);
        const detail = el('details','forecast-review-evidence');
        detail.append(el('summary','','Evidence and definition'));
        for (const line of [point.basis,point.reason,point.unit && 'Unit: ' + point.unit + (point.scale != null ? '; scale ' + point.scale : ''),
          point.observedAt && 'Observed: ' + point.observedAt,point.publicationAt && 'Published: ' + point.publicationAt,
          point.sourceIds.length && 'Sources: ' + point.sourceIds.join(', '),'Point: ' + point.id].filter(Boolean)) detail.append(el('p','',line));
        const wrap = el('div','forecast-review-observation');
        wrap.append(option,detail);
        return wrap;
      };
      for (const provider of model.providers) {
        const cell = el('td','forecast-review-provider');
        const options = candidates.filter(point => point.providerIds.includes(provider.id));
        for (const point of options) cell.append(sourceOption(point));
        const diagnostic = model.matrix.find(result => result.year === year && (result.providerId || result.provider) === provider.id)?.[metric];
        if (!options.length) {
          if (diagnostic?.value != null) cell.append(el('strong','',diagnostic.value));
          cell.append(el('span','forecast-review-gap',diagnostic?.value != null ? 'Observation is not a selectable point' : 'No figure available'));
        }
        if (diagnostic?.reason) {
          const why = el('details','forecast-review-evidence');
          why.append(el('summary','',options.length ? 'Provider outcome' : 'Why unavailable?'),el('p','',diagnostic.reason));
          cell.append(why);
        } else if (!options.length) cell.append(el('p','forecast-review-gap','No figure or diagnostic was recorded for this year and metric.'));
        row.append(cell);
      }
      const suggested = el('td','forecast-review-agent');
      for (const point of candidates.filter(candidate => candidate.eligible)) {
        const use = el('button','forecast-review-use','Use ' + point.value + ' · ' + point.provider);
        use.type = 'button';
        use.addEventListener('click',() => chooseSource(point));
        suggested.append(use,el('small','','Accepted by the saved source review'));
      }
      for (const point of calculations) {
        const display = el('div','forecast-review-calculation');
        display.append(el('strong','',point.value),el('small','',forecastProposalLabel(point)));
        if (point.unit || point.currency) display.append(el('p','forecast-review-units',forecastPointUnits(point)));
        for (const line of [point.reason || point.rationale,point.formulaId && 'Formula: ' + point.formulaId,
          point.inputIds.length && 'Inputs: ' + point.inputIds.join(', '),
          ['derived','model_forecast'].includes(point.origin) && !point.formulaId && 'No calculation formula was supplied for this proposal.'].filter(Boolean)) display.append(el('p','',line));
        const use = el('button','forecast-review-use',point.origin === 'derived' ? 'Use calculated proposal' : 'Use proposal');
        use.type = 'button';
        use.disabled = typeof point.numericValue !== 'number' || !Number.isFinite(point.numericValue);
        use.addEventListener('click',() => {
          try {
            forecastReviewWrite(draft,key,{mode:'suggested',value:point.numericValue,option_id:point.id});
            clearSource(); draft.reviewTableModes[key] = 'suggested';
            delete draft.reviewTableRaw[key]; delete draft.reviewTableErrors[key]; manual.value = '';
          } catch (failure) { draft.reviewTableErrors[key] = failure.message; }
          update(); notify();
        });
        display.append(use); suggested.append(display);
      }
      if (!suggested.children.length) suggested.append(el('p','forecast-review-gap','No accepted source or calculation was supplied.'));
      row.append(suggested);
      manual.addEventListener('input',() => {
        const raw = manual.value;
        draft.reviewTableRaw[key] = raw; draft.reviewTableModes[key] = 'manual';
        const parsed = forecastReviewNumber(raw,metric);
        try {
          forecastReviewWrite(draft,key,parsed.error ? null : {mode:'manual',value:parsed.value});
          clearSource();
          if (parsed.error) draft.reviewTableErrors[key] = parsed.error;
          else delete draft.reviewTableErrors[key];
        } catch (failure) { draft.reviewTableErrors[key] = failure.message; }
        update(); notify();
      });
      manualLabel.append(manual);
      manualCell.append(manualLabel,el('small','',unit),error);
      const clear = el('button','forecast-review-clear','Clear choice');
      clear.type = 'button';
      clear.addEventListener('click',() => {
        try {
          forecastReviewWrite(draft,key,null); clearSource();
          delete draft.reviewTableErrors[key]; delete draft.reviewTableRaw[key];
          draft.reviewTableModes[key] = 'none'; manual.value = '';
        } catch (failure) { draft.reviewTableErrors[key] = failure.message; }
        update(); notify();
      });
      finalNote.className = 'forecast-review-final-note';
      finalCell.setAttribute('aria-live','polite');
      finalCell.append(finalValue,finalSource,finalNote,clear);
      row.append(manualCell,finalCell);
      tbody.append(row);
      update();
    }
    table.append(caption,thead,tbody); shell.append(table); block.append(shell); section.append(block);
  }
  return section;
}
