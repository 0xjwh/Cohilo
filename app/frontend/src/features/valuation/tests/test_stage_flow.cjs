'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
const declarations = source.slice(0, source.indexOf("$('new-request').addEventListener"));
const definitions = JSON.parse(
  fs.readFileSync(
    path.join(__dirname, '../../../../../backend/features/valuation/orchestrator/workflow.json'),
    'utf8',
  ),
).stages;

class Node {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.style = {};
    this.className = '';
    this.text = '';
    this.isConnected = false;
    this.classList = {
      add: (...values) => {
        this.className += ' ' + values.join(' ');
      },
    };
  }
  set textContent(value) {
    this.text = String(value);
    this.children = [];
  }
  get textContent() {
    return this.text + this.children.map((child) => child.textContent || '').join('');
  }
  append(...children) {
    this.children.push(...children);
  }
  setAttribute(key, value) {
    this.attributes[key] = String(value);
  }
}

function harness() {
  const document = {
    createElement: (tag) => new Node(tag),
    createElementNS: (_, tag) => new Node(tag),
    createTextNode: (value) => ({ textContent: String(value) }),
  };
  const context = vm.createContext({ document, URLSearchParams, queueMicrotask: () => {} });
  vm.runInContext(declarations, context);
  vm.runInContext(
    'globalThis.subject = {stageFlowRows,stageFlowEdges,stageFlow,stageIsInProgress,stageStatusLabel};',
    context,
  );
  return context.subject;
}

function workflow() {
  return {
    nextStage: 'company_metadata',
    stages: definitions.map((stage) => ({
      id: stage.id,
      title: stage.id.replaceAll('_', ' '),
      dependsOn: stage.depends_on,
      status: 'not_started',
      review: { approved: false },
      canApprove: false,
      job: null,
    })),
  };
}

function descendants(node, predicate) {
  return node.children.flatMap((child) =>
    child instanceof Node
      ? [...(predicate(child) ? [child] : []), ...descendants(child, predicate)]
      : [],
  );
}

test('the whole real workflow fits a compact diagram and keeps acquisition branches together', () => {
  const { stageFlowRows } = harness();
  const w = workflow();
  const rows = stageFlowRows(w.stages);
  const all = rows.flat();
  assert.equal(all.length, w.stages.length);
  assert.equal(new Set(all.map((cell) => cell.stage.id)).size, w.stages.length);
  assert.ok(rows.length <= 5, 'The eleven stages should not require nine horizontal columns.');
  rows.forEach((row) => {
    assert.equal(
      new Set(row.map((cell) => cell.column)).size,
      row.length,
      'No two cards may occupy one grid cell.',
    );
    row.forEach((cell) => assert.ok(cell.column >= 1 && cell.column <= 3));
  });
  const sourceRow = rows.find((row) => row.some((cell) => cell.stage.id === 'market_data'));
  assert.deepEqual(Array.from(sourceRow, (cell) => cell.stage.id).sort(), [
    'earnings_reports',
    'forecasts',
    'market_data',
  ]);
  assert.ok(
    rows.indexOf(sourceRow) >
      rows.findIndex((row) => row.some((cell) => cell.stage.id === 'company_metadata')),
  );
});

test('diagram connections preserve every real dependency without inventing dependencies', () => {
  const { stageFlowEdges } = harness();
  const w = workflow();
  const drawn = Array.from(stageFlowEdges(w.stages), (edge) => ({ ...edge }));
  const actual = w.stages.flatMap((stage) =>
    stage.dependsOn.map((parent) => ({ from: parent, to: stage.id })),
  );
  const reachable = (edges, from, to, seen = new Set()) => {
    if (seen.has(from)) return false;
    seen.add(from);
    return edges
      .filter((edge) => edge.from === from)
      .some((edge) => edge.to === to || reachable(edges, edge.to, to, seen));
  };
  for (const from of w.stages)
    for (const to of w.stages) {
      assert.equal(
        reachable(drawn, from.id, to.id),
        reachable(actual, from.id, to.id),
        from.id + ' → ' + to.id,
      );
    }
  assert.ok(drawn.some((edge) => edge.from === 'market_data' && edge.to === 'normalized_data'));
  assert.ok(
    !reachable(drawn, 'market_data', 'data_readiness'),
    'Readiness does not acquire an unrelated market-data dependency.',
  );
});

test('only an active dispatch or a sent job shows an in-progress indicator', () => {
  const { stageIsInProgress, stageStatusLabel } = harness();
  const stage = { id: 'company_metadata', status: 'ready_to_run', review: { approved: false } };
  for (const status of ['ready', 'uncertain', 'completed', 'complete', 'invalid']) {
    stage.job = { status };
    assert.equal(stageIsInProgress(stage, {}), false, status);
  }
  stage.job = { status: 'ready' };
  assert.equal(stageStatusLabel(stage, {}), 'Ready to send');
  stage.job = { status: 'uncertain' };
  assert.equal(stageStatusLabel(stage, {}), 'Delivery unconfirmed');
  for (const status of ['sending', 'submitted', 'queued']) {
    stage.job = { status };
    assert.equal(stageIsInProgress(stage, {}), true, status);
  }
  stage.job = { status: 'completed' };
  assert.equal(
    stageIsInProgress(stage, { activeStage: stage.id }),
    true,
    'A newly requested rerun starts its own indicator immediately.',
  );
  assert.equal(stageIsInProgress(stage, { activeStage: 'forecasts' }), false);
});

test('flow links retain the estimation and stage, while cached results still require review', () => {
  const { stageFlow } = harness();
  const w = workflow();
  const current = w.stages[0];
  Object.assign(current, {
    status: 'awaiting_review',
    canApprove: true,
    job: { status: 'completed' },
    output: { hash: 'saved-evidence' },
  });
  const rendered = stageFlow({ id: 'selected-estimation' }, w, current, {}, {});
  const links = descendants(rendered, (node) => node.tagName === 'a');
  assert.equal(links.length, w.stages.length);
  for (const link of links) {
    const query = new URLSearchParams(link.href.slice(1));
    assert.equal(query.get('run'), 'selected-estimation');
    assert.equal(query.get('view'), 'stages');
    assert.equal(query.get('stage'), link.dataset.stageId);
  }
  const meter = descendants(rendered, (node) => node.tagName === 'progress')[0];
  assert.equal(meter.value, 0, 'Available evidence does not count as human approval.');
  assert.equal(meter.max, w.stages.length);
  const currentNode = links.find((link) => link.dataset.stageId === current.id);
  assert.equal(currentNode.attributes['aria-current'], 'step');
  assert.match(currentNode.textContent, /Needs review/);
  assert.ok(currentNode.className.includes('selected'));
  assert.equal(
    descendants(rendered, (node) => node.className.includes('stage-progress-spinner')).length,
    0,
  );
});

test('running nodes clear their spinner when a validated result arrives', () => {
  const { stageFlow } = harness();
  const w = workflow();
  const current = w.stages[0];
  Object.assign(current, { status: 'queued', job: { status: 'submitted' } });
  let rendered = stageFlow({ id: 'record' }, w, current, {}, {});
  assert.equal(
    descendants(rendered, (node) => node.className.includes('stage-progress-spinner')).length,
    1,
  );
  Object.assign(current, {
    status: 'awaiting_review',
    canApprove: true,
    job: { status: 'completed' },
    output: { hash: 'validated' },
  });
  rendered = stageFlow({ id: 'record' }, w, current, {}, {});
  assert.equal(
    descendants(rendered, (node) => node.className.includes('stage-progress-spinner')).length,
    0,
  );
  assert.match(rendered.textContent, /Needs review/);
});
