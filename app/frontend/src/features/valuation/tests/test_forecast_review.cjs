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
    this._text = '';
    this.className = '';
    this.checked = false;
    this.classList = {
      toggle: (name, active) => {
        const values = new Set(this.className.split(/\s+/).filter(Boolean));
        if (active) values.add(name);
        else values.delete(name);
        this.className = [...values].join(' ');
      },
    };
  }
  append(...nodes) {
    this.children.push(...nodes);
  }
  set textContent(value) {
    this._text = String(value);
    this.children = [];
  }
  get textContent() {
    return this._text + this.children.map((node) => node.textContent || '').join('');
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  addEventListener(name, callback) {
    this.events[name] = callback;
  }
}
function nodes(parent, predicate) {
  return parent.children.flatMap((node) => [
    ...(predicate(node) ? [node] : []),
    ...nodes(node, predicate),
  ]);
}
function harness() {
  const el = (tag, cls, value) => {
    const node = new Element(tag);
    if (cls) node.className = cls;
    if (value !== undefined && value !== null) node.textContent = value;
    return node;
  };
  const context = vm.createContext({ console, el, sectionHeading: (title) => el('h2', '', title) });
  for (const name of ['review-tables.js', 'forecast-review.js']) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, '../web', name), 'utf8'), context);
  }
  vm.runInContext(
    'globalThis.subject = {forecastReviewTables,forecastReviewModel,forecastReviewNumber};',
    context,
  );
  return context.subject;
}
function fixture() {
  const point = {
    id: 'eps-A',
    period: 'FY2027',
    metric: 'eps',
    value: '$15.00',
    numericValue: 15,
    currency: 'USD',
    unit: 'currency_per_share',
    scale: 1,
    provider: 'Provider A',
    providerIds: ['a'],
    eligible: true,
    basis: 'GAAP diluted',
    reason: 'Saved published observation.',
  };
  const revenue = {
    ...point,
    id: 'revenue-A',
    metric: 'revenue',
    value: '$2.00B',
    numericValue: 2000000000,
    unit: 'currency',
  };
  const stage = {
    id: 'forecasts',
    forecast: {
      periods: [{ id: 'FY2027' }],
      candidates: [point, revenue],
      suggestions: [],
      providerMatrix: [
        {
          year: 'FY2027',
          providerId: 'a',
          provider: 'Provider A',
          eps: { value: '$15.00', status: 'accepted', reason: 'Compatible published EPS.' },
          revenue: { value: '$2.00B', status: 'accepted', reason: 'Compatible published revenue.' },
        },
        {
          year: 'FY2027',
          providerId: 'b',
          provider: 'Provider B',
          eps: {
            value: null,
            status: 'access_restricted',
            reason: 'The selected endpoint requires a paid plan.',
          },
          revenue: {
            value: null,
            status: 'not_returned',
            reason: 'No annual revenue observation was returned.',
          },
        },
      ],
    },
  };
  const draft = { selections: {}, customization: '{"existing_setting": true}', dirty: false };
  return { stage, draft, item: { id: 'estimation' } };
}
function row(view, metric) {
  return nodes(view, (node) => node.dataset.reviewRow === 'forecast:FY2027:' + metric)[0];
}
function manual(view, metric) {
  return nodes(
    row(view, metric),
    (node) => node.attributes['aria-label'] === 'FY2027 manual ' + metric + ' proposal',
  )[0];
}
function choose(view, id) {
  const radio = nodes(
    view,
    (node) => node.tagName === 'INPUT' && node.type === 'radio' && node.value === id,
  )[0];
  radio.checked = true;
  radio.events.change();
}

test('separate EPS and revenue tables retain every provider and unavailable reason', () => {
  const { forecastReviewTables } = harness();
  const f = fixture();
  const view = forecastReviewTables(f.item, f.stage, f.draft);
  const tables = nodes(view, (node) => node.tagName === 'TABLE');
  assert.equal(tables.length, 2);
  assert.match(view.textContent, /Provider B/);
  assert.match(view.textContent, /The selected endpoint requires a paid plan/);
  assert.match(view.textContent, /No annual revenue observation was returned/);
  assert.equal(nodes(view, (node) => node.tagName === 'INPUT' && node.type === 'radio').length, 2);
  assert.match(row(view, 'eps').children.at(-1).textContent, /No selection/);
});

test('choosing a published source updates only that year and metric final column immediately', () => {
  const { forecastReviewTables } = harness();
  const f = fixture();
  let callbacks = 0;
  f.draft.onReviewTablesChange = () => callbacks++;
  const view = forecastReviewTables(f.item, f.stage, f.draft);
  choose(view, 'eps-A');
  assert.equal(f.draft.selections.FY2027.eps, 'eps-A');
  assert.equal(f.draft.selections.FY2027.revenue, undefined);
  assert.match(row(view, 'eps').children.at(-1).textContent, /\$15.00Provider A/);
  assert.match(row(view, 'revenue').children.at(-1).textContent, /No selection/);
  assert.equal(callbacks, 1);
});

test('manual EPS proposals preserve negative values and other customization without fabricating a source', () => {
  const { forecastReviewTables } = harness();
  const f = fixture();
  f.draft.selections.FY2027 = { eps: 'eps-A' };
  const view = forecastReviewTables(f.item, f.stage, f.draft);
  const input = manual(view, 'eps');
  input.value = '-2.75';
  input.events.input();
  const changes = JSON.parse(f.draft.customization);
  assert.equal(changes.existing_setting, true);
  assert.deepEqual(changes.review_values['forecast:FY2027:eps'], { mode: 'manual', value: -2.75 });
  assert.equal(f.draft.selections.FY2027, undefined);
  assert.match(row(view, 'eps').children.at(-1).textContent, /-2.75User proposal/);
  assert.match(row(view, 'eps').children.at(-1).textContent, /not a published estimate/);
});

test('invalid revenue removes a prior source and stays visible through repaint until corrected', () => {
  const { forecastReviewTables } = harness();
  const f = fixture();
  f.draft.selections.FY2027 = { revenue: 'revenue-A' };
  let view = forecastReviewTables(f.item, f.stage, f.draft);
  let input = manual(view, 'revenue');
  input.value = '-10';
  input.events.input();
  assert.equal(f.draft.selections.FY2027, undefined);
  assert.match(f.draft.reviewTableErrors['forecast:FY2027:revenue'], /zero or greater/);
  assert.match(row(view, 'revenue').children.at(-1).textContent, /Invalid entry/);
  view = forecastReviewTables(f.item, f.stage, f.draft);
  input = manual(view, 'revenue');
  assert.equal(input.value, '-10');
  assert.match(row(view, 'revenue').children.at(-1).textContent, /Invalid entry/);
  choose(view, 'revenue-A');
  assert.equal(f.draft.reviewTableErrors['forecast:FY2027:revenue'], undefined);
  assert.equal(f.draft.reviewTableRaw['forecast:FY2027:revenue'], undefined);
  assert.match(row(view, 'revenue').children.at(-1).textContent, /\$2.00BProvider A/);
});

test('number validation rejects nonfinite, empty, currency, hex and comma inputs', () => {
  const { forecastReviewNumber } = harness();
  for (const raw of ['', 'NaN', 'Infinity', '1e999', '0xff', '$12', '1,200'])
    assert.ok(forecastReviewNumber(raw, 'eps').error, raw);
  assert.equal(forecastReviewNumber('-1.5', 'eps').value, -1.5);
  assert.equal(forecastReviewNumber('0', 'revenue').value, 0);
});

test('supplied calculated options are labelled proposals and retain their point IDs', () => {
  const { forecastReviewTables } = harness();
  const f = fixture();
  f.stage.forecast.suggestions = [
    {
      id: 'calculated-eps',
      period: 'FY2027',
      metric: 'eps',
      origin: 'derived',
      value: 11,
      numericValue: 11,
      reason: 'Supplied model example using revenue and diluted share assumptions.',
      formulaId: 'EPS_EXAMPLE',
      inputIds: ['revenue-A', 'shares'],
    },
  ];
  const view = forecastReviewTables(f.item, f.stage, f.draft);
  assert.match(view.textContent, /EPS_EXAMPLE/);
  const use = nodes(
    row(view, 'eps'),
    (node) => node.tagName === 'BUTTON' && node.textContent === 'Use calculated proposal',
  )[0];
  use.events.click();
  assert.deepEqual(JSON.parse(f.draft.customization).review_values['forecast:FY2027:eps'], {
    mode: 'suggested',
    value: 11,
    option_id: 'calculated-eps',
  });
  assert.match(row(view, 'eps').children.at(-1).textContent, /Agent calculation · proposal/);
  assert.equal(f.draft.selections.FY2027, undefined);
});

test('forecast proposals preserve their actual origin instead of calling user inputs calculations', () => {
  const { forecastReviewTables } = harness();
  const f = fixture();
  f.stage.forecast.suggestions = [
    {
      id: 'user-eps',
      period: 'FY2027',
      metric: 'eps',
      origin: 'user_input',
      value: 18,
      numericValue: 18,
      reason: 'User supplied value.',
    },
  ];
  const view = forecastReviewTables(f.item, f.stage, f.draft);
  const use = nodes(
    row(view, 'eps'),
    (node) => node.tagName === 'BUTTON' && node.textContent === 'Use proposal',
  )[0];
  use.events.click();
  const final = row(view, 'eps').children.at(-1).textContent;
  assert.match(final, /User proposal/);
  assert.doesNotMatch(final, /Agent calculation/);
  assert.doesNotMatch(view.textContent, /No calculation formula/);
});

test('source scales stay explicit and a different source is selected without normalizing evidence', () => {
  const { forecastReviewTables } = harness();
  const f = fixture();
  f.stage.forecast.candidates.push({
    ...f.stage.forecast.candidates[1],
    id: 'revenue-B',
    provider: 'Provider B',
    providerIds: ['b'],
    value: '$3.00B',
    numericValue: 3,
    scale: 1000000000,
  });
  const original = JSON.stringify(f.stage.forecast);
  const view = forecastReviewTables(f.item, f.stage, f.draft);
  const option = nodes(
    row(view, 'revenue'),
    (node) => node.tagName === 'INPUT' && node.type === 'radio' && node.value === 'revenue-B',
  )[0];
  option.checked = true;
  option.events.change();
  const final = row(view, 'revenue').children.at(-1).textContent;
  assert.match(final, /\$3.00BProvider B/);
  assert.match(final, /source scale 1000000000/);
  assert.equal(f.draft.selections.FY2027.revenue, 'revenue-B');
  assert.equal(JSON.stringify(f.stage.forecast), original);
});
