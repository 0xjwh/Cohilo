'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.events = {};
    this.className = '';
    this._text = '';
    this.isConnected = true;
    this.classList = {
      add: (...values) => {
        this.className += ' ' + values.join(' ');
      },
      contains: (value) => this.className.split(/\s+/).includes(value),
      toggle: (value, on) => {
        const names = new Set(this.className.split(/\s+/).filter(Boolean));
        on ? names.add(value) : names.delete(value);
        this.className = [...names].join(' ');
      },
    };
  }
  set textContent(value) {
    this._text = String(value);
    this.children = [];
  }
  get textContent() {
    return this._text + this.children.map((child) => child.textContent ?? String(child)).join('');
  }
  append(...children) {
    for (const child of children) if (child instanceof Element) child.parentElement = this;
    this.children.push(...children);
  }
  prepend(...children) {
    this.children.unshift(...children);
  }
  replaceChildren(...children) {
    this._text = '';
    this.children = [];
    this.append(...children);
  }
  setAttribute(key, value) {
    this.attributes[key] = String(value);
  }
  getAttribute(key) {
    return this.attributes[key] ?? null;
  }
  addEventListener(key, callback) {
    this.events[key] = callback;
  }
  querySelectorAll(selector) {
    const selectors = selector.split(',').map((value) => value.trim());
    return descendants(this, (node) =>
      selectors.some((value) =>
        value.startsWith('.')
          ? node.classList.contains(value.slice(1))
          : node.tagName === value.toUpperCase(),
      ),
    );
  }
}

function descendants(node, predicate) {
  return node.children.flatMap((child) =>
    child instanceof Element
      ? [...(predicate(child) ? [child] : []), ...descendants(child, predicate)]
      : [],
  );
}
function find(node, predicate) {
  const result = descendants(node, predicate)[0];
  assert.ok(result, 'Expected a matching review control.');
  return result;
}

const scripts = ['review-tables.js', 'forecast-review.js', 'app.js'].map((name) => {
  const source = fs.readFileSync(path.join(__dirname, '../web', name), 'utf8');
  return name === 'app.js'
    ? source.slice(0, source.indexOf("$('new-request').addEventListener"))
    : source;
});

function stageModel() {
  return {
    id: 'market_data',
    canRun: true,
    canApprove: true,
    review: { comment: '', customization: {}, selections: {}, approved: false },
    input: { hash: 'input-hash' },
    output: {
      hash: 'output-hash',
      data: { data: { quote: 10 }, sources: [{ id: 'S1', url: 'https://example.com/quote' }] },
    },
    reviewTables: [
      {
        id: 'market_inputs',
        title: 'Market inputs',
        rows: [
          {
            id: 'input:/options/lookback_years',
            label: 'Lookback years',
            type: 'integer',
            location: 'input',
            constraints: { minimum: 1, maximum: 5 },
            original: 5,
            hasSuggestion: false,
            editable: true,
          },
          {
            id: 'output:/data/currency',
            label: 'Currency',
            type: 'string',
            location: 'output',
            constraints: { enum: ['USD', 'GBP'] },
            original: 'USD',
            hasSuggestion: false,
            editable: true,
          },
        ],
      },
    ],
  };
}

function harness(stage = stageModel()) {
  const document = {
    createElement: (tag) => new Element(tag),
    createElementNS: (_, tag) => new Element(tag),
    createTextNode: (value) => ({ textContent: String(value) }),
    querySelector: () => null,
    visibilityState: 'visible',
  };
  const context = vm.createContext({
    document,
    URLSearchParams,
    console,
    window: { history: { replaceState() {} }, scrollTo() {} },
    location: { hash: '#run=record&view=stages&stage=market_data' },
  });
  scripts.forEach((source) => vm.runInContext(source, context));
  vm.runInContext(
    `globalThis.subject={
    state,stageDraft,workflowState,reviewForm,stageReviewTables,forecastReviewTables,
    setAPI(callback) { api=callback; },
    setRefresh(callback) { refreshStageView=callback; },
    muteBackground() { paintStages=()=>{}; refresh=async()=>{}; pollCurrentStages=async()=>{}; }
  };`,
    context,
  );
  const subject = context.subject;
  subject.muteBackground();
  const item = { id: 'record', ticker: 'MU', kind: 'request' };
  const holder = new Element('section');
  holder.dataset.record = item.id;
  const entry = subject.workflowState(item);
  entry.snapshot = { revision: 7, stages: [stage] };
  const draft = subject.stageDraft(item, stage);
  const tables = stage.forecast
    ? subject.forecastReviewTables(item, stage, draft)
    : subject.stageReviewTables(item, stage, draft);
  const form = subject.reviewForm(item, stage, entry, holder);
  holder.append(tables, form);
  let refreshes = 0;
  subject.setRefresh(() => refreshes++);
  const custom = find(form, (node) => node.dataset.reviewField === 'customization');
  const save = find(
    form,
    (node) => node.tagName === 'BUTTON' && node.textContent === 'Save review',
  );
  const approve = find(
    form,
    (node) => node.tagName === 'BUTTON' && node.textContent.includes('Approve and continue'),
  );
  const rerun = find(
    form,
    (node) => node.tagName === 'BUTTON' && node.textContent.includes('Rerun from this stage'),
  );
  return {
    subject,
    item,
    stage,
    holder,
    entry,
    draft,
    tables,
    form,
    custom,
    save,
    approve,
    rerun,
    refreshes: () => refreshes,
  };
}

test('real table edits synchronize advanced JSON and live final values without mutating original evidence', () => {
  const h = harness();
  const before = JSON.stringify(h.stage.output);
  const input = find(
    h.tables,
    (node) => node.dataset.reviewField === 'input:/options/lookback_years:manual',
  );
  input.value = '3';
  input.events.input();
  assert.equal(JSON.parse(h.custom.value).review_values['input:/options/lookback_years'].value, 3);
  const finals = descendants(h.tables, (node) => node.className === 'review-final-value');
  assert.equal(finals[0].textContent, '3');
  assert.equal(h.save.disabled, false);
  assert.equal(h.rerun.disabled, false);
  assert.equal(
    h.approve.disabled,
    true,
    'An unapplied proposal needs agent verification before approval.',
  );
  assert.equal(JSON.stringify(h.stage.output), before);
});

test('invalid numeric and enum entries disable all actions until a saved value is selected', () => {
  const h = harness();
  for (const [rowId, value, event] of [
    ['input:/options/lookback_years', 'many', 'input'],
    ['output:/data/currency', 'not-a-currency', 'change'],
  ]) {
    const input = find(h.tables, (node) => node.dataset.reviewField === rowId + ':manual');
    input.value = value;
    input.events[event]();
    for (const button of [h.save, h.rerun, h.approve]) assert.equal(button.disabled, true);
    assert.ok(h.draft.reviewTableErrors[rowId]);
    const saved = find(h.tables, (node) => node.dataset.reviewField === rowId + ':original');
    saved.checked = true;
    saved.events.change();
    assert.equal(Object.keys(h.draft.reviewTableErrors).length, 0);
    assert.equal(h.save.disabled, false);
    assert.equal(h.rerun.disabled, false);
    assert.equal(h.approve.disabled, false);
  }
});

test('fixing advanced JSON clears stale raw text, modes and validation errors before repaint', () => {
  const h = harness();
  h.draft.reviewTableRaw = { 'forecast:FY2027:eps': 'not numeric' };
  h.draft.reviewTableModes = { 'forecast:FY2027:eps': 'manual' };
  h.draft.reviewTableErrors = { 'forecast:FY2027:eps': 'Enter a number.' };
  h.custom.value = '{unfinished';
  h.custom.events.input();
  assert.equal(h.save.disabled, true);
  h.custom.events.change();
  assert.equal(h.refreshes(), 0, 'Incomplete JSON must preserve the table draft.');
  assert.equal(Object.keys(h.draft.reviewTableRaw).length, 1);
  h.custom.value = '{"options":{"lookback_years":3}}';
  h.custom.events.input();
  h.custom.events.change();
  assert.equal(h.refreshes(), 1);
  for (const key of ['reviewTableRaw', 'reviewTableModes', 'reviewTableErrors'])
    assert.equal(Object.keys(h.draft[key]).length, 0, key);
  assert.deepEqual(JSON.parse(h.draft.customization), { options: { lookback_years: 3 } });
});

test('Save review posts the table proposal and free text through the actual form handler', async () => {
  const h = harness();
  const field = find(
    h.tables,
    (node) => node.dataset.reviewField === 'input:/options/lookback_years:manual',
  );
  field.value = '2';
  field.events.input();
  const comment = find(h.form, (node) => node.dataset.reviewField === 'comment');
  comment.value = 'Include a longer comparison.';
  comment.events.input();
  let submitted;
  h.subject.setAPI(async (url, payload) => {
    submitted = { url, payload };
    return h.entry.snapshot;
  });
  await h.save.events.click();
  assert.equal(submitted.url, 'api/stages');
  assert.equal(submitted.payload.action, 'save');
  assert.equal(submitted.payload.revision, 7);
  assert.equal(
    submitted.payload.customization.review_values['input:/options/lookback_years'].value,
    2,
  );
  assert.equal(submitted.payload.comment, 'Include a longer comparison.');
  assert.equal(Object.keys(submitted.payload.selections).length, 0);
  assert.equal(h.entry.busy, false);
});

test('forecast source radio choices reach the saved selections payload without becoming manual overrides', async () => {
  const stage = stageModel();
  stage.id = 'forecasts';
  stage.reviewTables = [];
  stage.forecast = {
    periods: [{ id: 'FY2027' }],
    candidates: [
      {
        id: 'eps-point',
        period: 'FY2027',
        metric: 'eps',
        providerId: 'publisher',
        provider: 'Publisher',
        value: '12.50',
        numericValue: 12.5,
        eligible: true,
        currency: 'USD',
        unit: 'currency_per_share',
        scale: 1,
      },
      {
        id: 'revenue-point',
        period: 'FY2027',
        metric: 'revenue',
        providerId: 'publisher',
        provider: 'Publisher',
        value: '100000000',
        numericValue: 100000000,
        eligible: true,
        currency: 'USD',
        unit: 'currency',
        scale: 1,
      },
    ],
    providerMatrix: [{ providerId: 'publisher', provider: 'Publisher', year: 'FY2027' }],
  };
  const h = harness(stage);
  for (const id of ['eps-point', 'revenue-point']) {
    const radio = find(h.tables, (node) => node.type === 'radio' && node.value === id);
    radio.checked = true;
    radio.events.change();
  }
  assert.equal(h.save.disabled, false);
  assert.equal(h.approve.disabled, false);
  let submitted;
  h.subject.setAPI(async (_, payload) => {
    submitted = payload;
    return h.entry.snapshot;
  });
  await h.save.events.click();
  assert.deepEqual(JSON.parse(JSON.stringify(submitted.selections)), {
    FY2027: { eps: 'eps-point', revenue: 'revenue-point' },
  });
  assert.equal(submitted.customization.review_values, undefined);
});
