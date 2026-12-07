'use strict';

// These controls propose inputs for an agent rerun; saved service outputs stay intact.
function readReviewValues(draft) {
  const customization = JSON.parse(draft.customization || '{}');
  if (!customization || Array.isArray(customization) || typeof customization !== 'object') throw new Error('Input changes must be a JSON object.');
  const values = Object.hasOwn(customization,'review_values') ? customization.review_values : {};
  if (!values || Array.isArray(values) || typeof values !== 'object') throw new Error('Review values must be a JSON object.');
  return values;
}

function writeReviewValue(draft, rowId, choice) {
  const customization = JSON.parse(draft.customization || '{}');
  if (!customization || Array.isArray(customization) || typeof customization !== 'object') throw new Error('Fix the JSON input changes before editing this table.');
  const values = {...readReviewValues(draft)};
  if (choice) values[rowId] = choice;
  else delete values[rowId];
  if (Object.keys(values).length) customization.review_values = values;
  else delete customization.review_values;
  draft.customization = JSON.stringify(customization,null,2);
  draft.dirty = true;
}

function parseReviewTableValue(row, raw) {
  const rules = row.constraints || {};
  const text = String(raw ?? '').trim();
  let value;
  if (!text && rules.nullable) value = null;
  else if (row.type === 'number' || row.type === 'integer') {
    if (!text || !/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(text)) return {error:'Enter a number.'};
    value = Number(text);
    if (!Number.isFinite(value)) return {error:'Enter a finite number.'};
    if (row.type === 'integer' && !Number.isInteger(value)) return {error:'Enter a whole number.'};
  } else if (row.type === 'boolean') {
    if (text !== 'true' && text !== 'false') return {error:'Choose Yes or No.'};
    value = text === 'true';
  } else {
    value = String(raw ?? '');
    if (rules.format === 'date') {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) return {error:'Use a valid date in YYYY-MM-DD format.'};
      const date = new Date(text + 'T00:00:00Z');
      if (Number.isNaN(date.getTime()) || date.toISOString().slice(0,10) !== text) return {error:'Enter a valid calendar date.'};
      value = text;
    }
    if (rules.format === 'date-time') {
      if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/.test(text) || Number.isNaN(Date.parse(text))) return {error:'Enter a timestamp with a timezone, such as 2026-12-01T11:00:00Z.'};
      const date = new Date(text.slice(0,10) + 'T00:00:00Z');
      if (date.toISOString().slice(0,10) !== text.slice(0,10)) return {error:'Enter a valid calendar date in the timestamp.'};
      value = text;
    }
    if (rules.format === 'uri' && !/^https?:\/\/\S+$/i.test(text)) return {error:'Enter a complete HTTP or HTTPS URL.'};
  }
  if (value !== null && typeof value === 'number') {
    if (rules.minimum !== undefined && value < rules.minimum) return {error:'Enter a value of at least ' + rules.minimum + '.'};
    if (rules.maximum !== undefined && value > rules.maximum) return {error:'Enter a value no greater than ' + rules.maximum + '.'};
    if (rules.exclusiveMinimum !== undefined && value <= rules.exclusiveMinimum) return {error:'Enter a value greater than ' + rules.exclusiveMinimum + '.'};
    if (rules.exclusiveMaximum !== undefined && value >= rules.exclusiveMaximum) return {error:'Enter a value below ' + rules.exclusiveMaximum + '.'};
    if (rules.multipleOf !== undefined && Math.abs(value / rules.multipleOf - Math.round(value / rules.multipleOf)) > 1e-9) return {error:'Use increments of ' + rules.multipleOf + '.'};
  }
  if (typeof value === 'string') {
    if (rules.minLength !== undefined && Array.from(value).length < rules.minLength) return {error:'Enter at least ' + rules.minLength + ' characters.'};
    if (rules.maxLength !== undefined && Array.from(value).length > rules.maxLength) return {error:'Use at most ' + rules.maxLength + ' characters.'};
    if (rules.pattern && !(new RegExp(rules.pattern)).test(value)) return {error:'Use the required format for ' + row.label + '.'};
  }
  if (rules.enum && !rules.enum.some(option => Object.is(option,value))) return {error:'Choose one of the listed values.'};
  return {value};
}

function reviewDisplayValue(value) {
  if (value === null || value === undefined) return 'Not supplied';
  if (typeof value === 'boolean') return value ? 'Yes' : 'No';
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}

function stageReviewTables(item, stage, draft) {
  const models = stage.reviewTables || [];
  if (!models.length) return null;
  draft.reviewTableErrors ||= {};
  draft.reviewTableRaw ||= {};
  const section = el('section','visual-stage-review');
  section.append(sectionHeading('Review the stage values'));
  section.append(el('p','visual-review-intro','Compare the supplied values, choose an available option, or propose a correction. Your final choice updates as you edit. Corrections are passed to the agent for the next run.'));
  for (const model of models) {
    const group = el(model.collapsed ? 'details' : 'section','review-value-group');
    if (model.collapsed) group.append(el('summary','review-secondary-summary',model.title + ' · supporting details'));
    const shell = el('div','review-value-scroll review-table-scroll');
    shell.dataset.reviewTableId = model.id;
    shell.tabIndex = 0;
    shell.setAttribute('role','region');
    shell.setAttribute('aria-label',model.title + ' review table');
    const table = el('table','review-value-table');
    const caption = el('caption','',model.title);
    table.append(caption);
    const head = el('thead');
    const titles = el('tr');
    for (const title of ['Variable','Saved input or result','Agent suggestion','Your entry','Final review value']) {
      const cell = el('th','',title);
      cell.scope = 'col';
      titles.append(cell);
    }
    head.append(titles);
    const body = el('tbody');
    for (const row of model.rows || []) body.append(reviewValueRow(item,stage,row,draft));
    table.append(head,body);
    shell.append(table);
    if (model.description) group.append(el('p','review-group-description',model.description));
    group.append(shell);
    section.append(group);
  }
  return section;
}

function reviewValueRow(item, stage, row, draft) {
  const tr = el('tr','review-value-row');
  tr.dataset.reviewRow = row.id;
  const heading = el('th','review-variable');
  heading.scope = 'row';
  heading.append(el('strong','',row.label));
  if (row.unit || row.currency) heading.append(el('small','review-unit',[row.currency,row.unit === 'fraction' ? 'fraction (decimal input)' : row.unit,row.scale && row.scale !== 1 ? 'scale ' + row.scale : null].filter(Boolean).join(' · ')));
  if (row.basis || row.origin) heading.append(el('small','review-source',[row.basis,row.origin].filter(Boolean).join(' · ')));
  if (row.formulaId || row.inputIds?.length || row.rationale) {
    const explanation = el('details','review-calculation-details');
    explanation.append(el('summary','',row.formulaId ? 'Calculation and inputs' : 'Reason and inputs'));
    if (row.formulaId) explanation.append(el('p','','Formula: ' + row.formulaId));
    if (row.inputIds?.length) explanation.append(el('p','','Input points: ' + row.inputIds.join(', ')));
    if (row.rationale) explanation.append(el('p','',row.rationale));
    heading.append(explanation);
  }
  if (row.sourceIds?.length) {
    const references = el('small','review-source','Sources: ');
    const sources = stage.output?.data?.sources || [];
    row.sourceIds.forEach((id,index) => {
      const source = sources.find(item => item.id === id);
      const link = el(source && /^https?:\/\//.test(source.url || '') ? 'a' : 'span','',id);
      if (source && link.tagName.toLowerCase() === 'a') {
        link.href = source.url;
        link.target = '_blank';
        link.rel = 'noopener';
        link.title = [source.title,source.locator,source.accessed_at].filter(Boolean).join(' · ');
      }
      if (index) references.append(el('span','',', '));
      references.append(link);
    });
    heading.append(references);
  }
  const original = el('td');
  const suggested = el('td');
  const manual = el('td','review-manual');
  const final = el('td','review-final');
  const finalValue = el('strong','review-final-value');
  const finalOrigin = el('small','review-final-origin');
  final.append(finalValue,finalOrigin);
  const radios = [];
  const group = 'review-' + item.id + '-' + stage.id + '-' + row.id;
  let input;
  let current;
  try { current = readReviewValues(draft)[row.id]; } catch (error) {
    draft.reviewTableErrors[row.id] = error.message;
  }
  const errorBox = el('p','review-input-error');
  errorBox.setAttribute('role','status');
  const updateFinal = () => {
    const problem = draft.reviewTableErrors[row.id];
    finalValue.textContent = problem ? 'Check your entry' : reviewDisplayValue(current ? current.value : row.original);
    finalOrigin.textContent = problem || (current ? current.mode === 'manual' ? 'Your proposal · agent rerun required' : 'Agent suggestion · awaiting review' : row.originalOrigin || 'Saved ' + (row.location === 'input' ? 'input' : 'result'));
    final.classList.toggle('has-proposal',!!current);
    final.classList.toggle('has-error',!!problem);
    errorBox.textContent = problem || '';
    if (input) input.setAttribute('aria-invalid',String(!!problem));
    for (const {control,mode} of radios) control.checked = mode === (current?.mode || 'original');
  };
  const notify = () => { updateFinal(); draft.onReviewTablesChange?.(); };
  const choose = (mode,value) => {
    try {
      writeReviewValue(draft,row.id,mode === 'original' ? null : {mode,value});
      current = mode === 'original' ? undefined : {mode,value};
      delete draft.reviewTableErrors[row.id];
      delete draft.reviewTableRaw[row.id];
    } catch (error) { draft.reviewTableErrors[row.id] = error.message; }
    notify();
  };
  const option = (cell,mode,value,label) => {
    if (!row.editable) { cell.append(el('span','review-saved-value',reviewDisplayValue(value))); return; }
    const wrap = el('label','review-option');
    const control = el('input');
    control.type = 'radio';
    control.name = group;
    control.value = mode;
    control.dataset.reviewField = row.id + ':' + mode;
    control.setAttribute('aria-label',label + ' for ' + row.label);
    control.addEventListener('change',() => { if (control.checked) choose(mode,value); });
    radios.push({control,mode});
    wrap.append(control,el('span','review-saved-value',reviewDisplayValue(value)));
    cell.append(wrap);
  };
  option(original,'original',row.original,'Use saved value');
  if (row.originalOrigin) original.append(el('small','review-source',row.originalOrigin));
  if (row.hasSuggestion) option(suggested,'suggested',row.suggested,'Use agent suggestion');
  else suggested.append(el('span','review-unavailable','No suggestion supplied'));
  if (row.editable) {
    const rules = row.constraints || {};
    const choices = rules.enum || (row.type === 'boolean' ? [true,false] : null);
    input = el(choices ? 'select' : 'input','review-manual-input');
    input.dataset.reviewField = row.id + ':manual';
    input.setAttribute('aria-label','Your entry for ' + row.label);
    if (choices) {
      const empty = el('option','','Choose a value');
      empty.value = '';
      input.append(empty);
      for (const value of choices) {
        const choice = el('option','',reviewDisplayValue(value));
        choice.value = String(value);
        input.append(choice);
      }
    } else {
      input.type = rules.format === 'date' ? 'date' : 'text';
      if (['number','integer'].includes(row.type)) input.inputMode = row.type === 'integer' ? 'numeric' : 'decimal';
      if (rules.maxLength !== undefined) input.maxLength = rules.maxLength;
      input.placeholder = row.type === 'integer' ? 'Whole number' : row.type === 'number' ? 'Number' : 'Enter a correction';
    }
    input.value = Object.hasOwn(draft.reviewTableRaw,row.id) ? draft.reviewTableRaw[row.id] : current?.mode === 'manual' ? String(current.value ?? '') : '';
    const onInput = () => {
      draft.reviewTableRaw[row.id] = input.value;
      draft.dirty = true;
      const parsed = parseReviewTableValue(row,input.value);
      if (parsed.error) {
        draft.reviewTableErrors[row.id] = parsed.error;
        current = {mode:'manual',value:null};
      } else {
        try {
          writeReviewValue(draft,row.id,{mode:'manual',value:parsed.value});
          current = {mode:'manual',value:parsed.value};
          delete draft.reviewTableErrors[row.id];
        } catch (error) { draft.reviewTableErrors[row.id] = error.message; }
      }
      notify();
    };
    input.addEventListener(choices ? 'change' : 'input',onInput);
    manual.append(input,errorBox);
    const reset = el('button','review-reset','Use saved value');
    reset.type = 'button';
    reset.addEventListener('click',() => { input.value = ''; choose('original',row.original); });
    manual.append(reset);
  } else manual.append(el('small','review-unavailable','Use feedback to request a correction'));
  updateFinal();
  tr.append(heading,original,suggested,manual,final);
  return tr;
}
