'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.events = {};
    this.className = '';
    this.text = '';
    this.value = '';
    this.classList = {
      toggle: (name, on) => {
        const classes = new Set(this.className.split(' ').filter(Boolean));
        on ? classes.add(name) : classes.delete(name);
        this.className = [...classes].join(' ');
      },
    };
  }
  set textContent(value) {
    this.text = String(value);
    this.children = [];
  }
  get textContent() {
    return this.text + this.children.map((child) => child.textContent ?? String(child)).join('');
  }
  append(...children) {
    this.children.push(...children);
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  addEventListener(name, callback) {
    this.events[name] = callback;
  }
}

const script = fs.readFileSync(path.join(__dirname, '../web/review-tables.js'), 'utf8');
function harness() {
  const context = vm.createContext({ console });
  context.el = (tag, cls, value) => {
    const node = new Element(tag);
    node.className = cls || '';
    if (value !== undefined && value !== null) node.textContent = value;
    return node;
  };
  context.sectionHeading = (value) => context.el('h2', '', value);
  vm.runInContext(script, context);
  return context;
}
function descendants(node, predicate) {
  return node.children.flatMap((child) =>
    child instanceof Element
      ? [...(predicate(child) ? [child] : []), ...descendants(child, predicate)]
      : [],
  );
}
function model() {
  return {
    id: 'company_metadata',
    reviewTables: [
      {
        id: 'identity',
        title: 'Company identity',
        description: 'Issuer and security',
        rows: [
          {
            id: 'output:/data/security/price_currency',
            label: 'Price currency',
            type: 'string',
            location: 'output',
            constraints: { enum: ['USD', 'GBP'] },
            original: 'USD',
            suggested: 'GBP',
            hasSuggestion: true,
            editable: true,
            sourceIds: ['S1'],
          },
          {
            id: 'output:/data/company/cik',
            label: 'CIK',
            type: 'string',
            location: 'output',
            constraints: { minLength: 1 },
            original: '0000723125',
            hasSuggestion: false,
            editable: false,
          },
        ],
      },
      {
        id: 'calendar',
        title: 'Fiscal calendar',
        rows: [
          {
            id: 'input:/options/forecast_fiscal_years',
            label: 'Forecast years',
            type: 'integer',
            location: 'input',
            constraints: { minimum: 1, maximum: 5 },
            original: 5,
            hasSuggestion: false,
            editable: true,
          },
        ],
      },
    ],
  };
}

test('type validation preserves finite numbers, negatives where allowed, booleans, dates and enum membership', () => {
  const { parseReviewTableValue: parse } = harness();
  assert.equal(parse({ type: 'number' }, '-1.4').value, -1.4);
  assert.equal(
    parse({ type: 'number', constraints: { minimum: 0 } }, '-1.4').error,
    'Enter a value of at least 0.',
  );
  for (const raw of ['', 'Infinity', 'NaN', '1usd', '1e400'])
    assert.ok(parse({ type: 'number' }, raw).error, raw);
  assert.ok(parse({ type: 'integer' }, '2.5').error);
  assert.equal(parse({ type: 'boolean' }, 'false').value, false);
  assert.ok(parse({ type: 'boolean' }, 'yes').error);
  assert.equal(
    parse({ type: 'string', constraints: { format: 'date' } }, '2028-02-29').value,
    '2028-02-29',
  );
  assert.ok(parse({ type: 'string', constraints: { format: 'date' } }, '2027-02-29').error);
  assert.ok(parse({ type: 'string', constraints: { enum: ['USD', 'GBP'] } }, 'EUR').error);
  assert.ok(parse({ type: 'string', constraints: { minLength: 1 } }, '').error);
});

test('review values preserve unrelated JSON and reject malformed advanced input changes', () => {
  const { writeReviewValue, readReviewValues } = harness();
  const draft = { customization: '{"options":{"include_business_profile":false}}' };
  writeReviewValue(draft, 'input:/options/forecast_fiscal_years', { mode: 'manual', value: 4 });
  assert.deepEqual(JSON.parse(draft.customization), {
    options: { include_business_profile: false },
    review_values: { 'input:/options/forecast_fiscal_years': { mode: 'manual', value: 4 } },
  });
  assert.equal(draft.dirty, true);
  writeReviewValue(draft, 'input:/options/forecast_fiscal_years', null);
  assert.deepEqual(JSON.parse(draft.customization), {
    options: { include_business_profile: false },
  });
  for (const value of ['{bad json', '[]', 'null', '{"review_values":[]}']) {
    const broken = { customization: value };
    assert.throws(() => readReviewValues(broken));
    assert.equal(broken.customization, value);
  }
});

test('stage review is split into meaningful tables with final columns and source identifiers', () => {
  const { stageReviewTables } = harness();
  const rendered = stageReviewTables({ id: 'record' }, model(), { customization: '{}' });
  assert.equal(descendants(rendered, (node) => node.tagName === 'table').length, 2);
  assert.deepEqual(
    descendants(rendered, (node) => node.tagName === 'caption').map((node) => node.textContent),
    ['Company identity', 'Fiscal calendar'],
  );
  assert.equal(
    descendants(rendered, (node) => node.className.includes('review-final-value')).length,
    3,
  );
  assert.match(rendered.textContent, /Sources: S1/);
  assert.equal(
    descendants(rendered, (node) => node.dataset.reviewField === 'output:/data/company/cik:manual')
      .length,
    0,
    'Read-only identifiers cannot be silently replaced.',
  );
});

test('selecting a suggestion updates the final column, and resetting restores saved output unchanged', () => {
  const { stageReviewTables } = harness();
  let changes = 0;
  const draft = { customization: '{}', onReviewTablesChange: () => changes++ };
  const stage = model();
  const rendered = stageReviewTables({ id: 'record' }, stage, draft);
  const suggested = descendants(
    rendered,
    (node) => node.dataset.reviewField === 'output:/data/security/price_currency:suggested',
  )[0];
  suggested.checked = true;
  suggested.events.change();
  const final = descendants(rendered, (node) => node.className.includes('review-final-value'))[0];
  assert.equal(final.textContent, 'GBP');
  assert.equal(
    JSON.parse(draft.customization).review_values['output:/data/security/price_currency'].value,
    'GBP',
  );
  const reset = descendants(rendered, (node) => node.className === 'review-reset')[0];
  reset.events.click();
  assert.equal(final.textContent, 'USD');
  assert.deepEqual(JSON.parse(draft.customization), {});
  assert.equal(stage.reviewTables[0].rows[0].original, 'USD');
  assert.equal(changes, 2);
});

test('manual edits update final values live and invalid text survives rerenders without becoming an output', () => {
  const { stageReviewTables } = harness();
  let changes = 0;
  const draft = { customization: '{}', onReviewTablesChange: () => changes++ };
  let rendered = stageReviewTables({ id: 'record' }, model(), draft);
  const field = descendants(
    rendered,
    (node) => node.dataset.reviewField === 'input:/options/forecast_fiscal_years:manual',
  )[0];
  field.value = '4';
  field.events.input();
  assert.equal(
    JSON.parse(draft.customization).review_values['input:/options/forecast_fiscal_years'].value,
    4,
  );
  assert.match(rendered.textContent, /Your proposal/);
  field.value = 'many';
  field.events.input();
  assert.equal(draft.reviewTableErrors['input:/options/forecast_fiscal_years'], 'Enter a number.');
  assert.equal(
    JSON.parse(draft.customization).review_values['input:/options/forecast_fiscal_years'].value,
    4,
    'Invalid raw text must not become a typed proposal.',
  );
  rendered = stageReviewTables({ id: 'record' }, model(), draft);
  const restored = descendants(
    rendered,
    (node) => node.dataset.reviewField === 'input:/options/forecast_fiscal_years:manual',
  )[0];
  assert.equal(restored.value, 'many');
  assert.match(rendered.textContent, /Check your entry/);
  assert.equal(changes, 2);
});
