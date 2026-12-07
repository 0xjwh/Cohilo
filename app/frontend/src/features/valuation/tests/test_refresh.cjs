'use strict';

// Exercise the app's real refresh functions without browser packages or a server.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, '../web/app.js'), 'utf8');
const declarations = script.slice(0, script.indexOf("$('new-request').addEventListener"));

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    this.events = {};
    this.className = '';
    this._text = '';
    this.isConnected = true;
    this.classList = {
      add: (...names) => {
        this.className += ' ' + names.join(' ');
      },
      contains: (name) => this.className.split(/\s+/).includes(name),
      toggle: () => {},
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
    children.forEach((child) => {
      if (child instanceof Element) child.parentElement = this;
    });
    this.children.push(...children);
  }
  prepend(...children) {
    children.forEach((child) => {
      if (child instanceof Element) child.parentElement = this;
    });
    this.children.unshift(...children);
  }
  replaceChildren(...children) {
    this._text = '';
    this.children = [];
    this.append(...children);
  }
  setAttribute(name, value) {
    this.attributes[name] = String(value);
  }
  getAttribute(name) {
    return this.attributes[name] ?? null;
  }
  addEventListener(name, callback) {
    this.events[name] = callback;
  }
  contains(node) {
    return (
      node === this ||
      this.children.some((child) => child instanceof Element && child.contains(node))
    );
  }
  focus() {
    if (this.ownerDocument) this.ownerDocument.activeElement = this;
  }
  setSelectionRange(start, end, direction) {
    this.selectionStart = start;
    this.selectionEnd = end;
    this.selectionDirection = direction;
  }
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] ?? null;
  }
  querySelectorAll(selector) {
    const selectors = selector.split(',').map((s) => s.trim());
    return this.children.flatMap((child) =>
      child instanceof Element
        ? [
            ...(selectors.some((s) =>
              s.startsWith('.')
                ? child.classList.contains(s.slice(1))
                : child.tagName === s.toUpperCase(),
            )
              ? [child]
              : []),
            ...child.querySelectorAll(selector),
          ]
        : [],
    );
  }
}

function harness() {
  const nodes = new Map();
  const document = {
    createElement: (tag) => Object.assign(new Element(tag), { ownerDocument: document }),
    createElementNS: (_, tag) => Object.assign(new Element(tag), { ownerDocument: document }),
    createTextNode: (text) => ({ textContent: String(text) }),
    getElementById: (id) => {
      if (!nodes.has(id)) nodes.set(id, new Element('div'));
      return nodes.get(id);
    },
    querySelector: () => null,
    querySelectorAll: () => [],
    activeElement: null,
    visibilityState: 'visible',
  };
  const context = vm.createContext({
    document,
    URLSearchParams,
    console,
    setTimeout,
    clearTimeout,
    performance,
    navigator: {},
    location: { hash: '#run=record&view=stages&stage=company_metadata' },
    window: { history: { replaceState() {} }, scrollTo() {}, scrollX: 0, scrollY: 0 },
  });
  vm.runInContext(declarations, context);
  vm.runInContext(
    `globalThis.subject = {
    state, stageWorkflows, stageDrafts, workflowState, loadStages, changeJob, stageJob, stageDraft, refreshStageView,
    pollCurrentStages: () => pollCurrentStages(),
    setAPI(callback) { api = callback; },
    setPainter(callback) { paintStages = callback; }
  };`,
    context,
  );
  const subject = context.subject;
  vm.runInContext('historyList = () => {};', context);
  const item = { id: 'record', ticker: 'MU', kind: 'request' };
  subject.state.selected = item.id;
  subject.state.tab = 'stages';
  subject.state.records = [item];
  const holder = new Element('section');
  holder.dataset.record = item.id;
  holder.dataset.stage = 'company_metadata';
  document.querySelector = (selector) => (selector === '.workflow-view' ? holder : null);
  let paints = 0;
  subject.setPainter(() => paints++);
  return { subject, item, holder, context, document, paints: () => paints };
}

function snapshot(revision, status = 'ready') {
  return {
    revision,
    stages: [
      {
        id: 'company_metadata',
        status: 'ready_to_run',
        review: { approved: false },
        job: { id: 'job', status },
      },
    ],
  };
}

test('unchanged workflow responses do not rebuild the review form', async () => {
  const h = harness();
  const entry = h.subject.workflowState(h.item);
  entry.snapshot = snapshot(1);
  h.subject.setAPI(async () => snapshot(1));
  await h.subject.loadStages(h.item, h.holder, true);
  assert.equal(
    h.paints(),
    0,
    'periodic polling must not disturb focus, selections or open details',
  );
});

test('saved output is detected even when review revision and approved count stay unchanged', async () => {
  const h = harness();
  const entry = h.subject.workflowState(h.item);
  entry.snapshot = snapshot(1);
  const finished = snapshot(1, 'completed');
  finished.stages[0].status = 'awaiting_review';
  finished.stages[0].output = { hash: 'saved-output' };
  h.subject.setAPI(async () => finished);
  await h.subject.loadStages(h.item, h.holder, true);
  assert.equal(entry.snapshot.stages[0].job.status, 'completed');
  assert.equal(h.paints(), 1);
});

test('visible workflow polling covers manual, uncertain and completed job statuses', async () => {
  const h = harness();
  const entry = h.subject.workflowState(h.item);
  let requests = 0;
  h.subject.setAPI(async () => {
    requests++;
    return entry.snapshot;
  });
  for (const status of ['ready', 'uncertain', 'completed']) {
    entry.snapshot = snapshot(1, status);
    await h.subject.pollCurrentStages();
  }
  assert.equal(
    requests,
    3,
    'saved output and source changes must be detected for every visible workflow',
  );
  h.document.visibilityState = 'hidden';
  await h.subject.pollCurrentStages();
  assert.equal(requests, 3, 'background tabs should not keep polling');
});

test('changed output preserves unsaved feedback, details, focus, caret and scroll', async () => {
  const h = harness();
  const entry = h.subject.workflowState(h.item);
  entry.snapshot = snapshot(1);
  const stage = entry.snapshot.stages[0];
  const draft = h.subject.stageDraft(h.item, stage);
  draft.comment = 'Keep this unsaved feedback.';
  draft.dirty = true;
  let detail, textarea, diagram;
  h.context.window.scrollTo = (x, y) => {
    h.context.window.scrollX = x;
    h.context.window.scrollY = y;
  };
  const paintForm = () => {
    const current = h.subject.stageDraft(h.item, entry.snapshot.stages[0]);
    detail = h.document.createElement('details');
    detail.className = 'customize-stage';
    detail.open = false;
    const summary = h.document.createElement('summary');
    summary.textContent = 'Customize the next run';
    textarea = h.document.createElement('textarea');
    textarea.dataset.reviewField = 'comment';
    textarea.value = current.comment;
    detail.append(summary, textarea);
    diagram = h.document.createElement('div');
    diagram.className = 'stage-flow-scroll';
    diagram.scrollLeft = 0;
    h.holder.replaceChildren(diagram, detail);
    h.context.window.scrollX = h.context.window.scrollY = 0;
  };
  paintForm();
  detail.open = true;
  diagram.scrollLeft = 141;
  h.context.window.scrollX = 19;
  h.context.window.scrollY = 275;
  textarea.focus();
  textarea.setSelectionRange(5, 12, 'forward');
  h.subject.setPainter(paintForm);
  const finished = snapshot(1, 'completed');
  finished.stages[0].output = { hash: 'new-output' };
  h.subject.setAPI(async () => finished);
  await h.subject.loadStages(h.item, h.holder, true);
  assert.equal(textarea.value, 'Keep this unsaved feedback.');
  assert.equal(detail.open, true);
  assert.equal(h.document.activeElement, textarea);
  assert.equal(textarea.selectionStart, 5);
  assert.equal(textarea.selectionEnd, 12);
  assert.equal(diagram.scrollLeft, 141);
  assert.equal(h.context.window.scrollX, 19);
  assert.equal(h.context.window.scrollY, 275);
  assert.equal(h.subject.stageDraft(h.item, finished.stages[0]), draft);
});

test('a late GET cannot overwrite a newer dispatch response', async () => {
  const h = harness();
  const entry = h.subject.workflowState(h.item);
  entry.snapshot = snapshot(1);
  let resolveRead;
  const staleRead = new Promise((resolve) => {
    resolveRead = resolve;
  });
  h.subject.setAPI((url) =>
    url === 'api/stages/dispatch'
      ? Promise.resolve({ workflow: snapshot(3, 'submitted'), message: 'Sent.' })
      : staleRead,
  );
  const reading = h.subject.loadStages(h.item, h.holder, true);
  await h.subject.changeJob(h.item, entry.snapshot.stages[0], entry, h.holder, 'dispatch');
  resolveRead(snapshot(1));
  await reading;
  assert.equal(entry.snapshot.revision, 3);
  assert.equal(entry.snapshot.stages[0].job.status, 'submitted');
});

test('a completed job never offers to dispatch that job again', () => {
  const h = harness();
  h.subject.state.dispatchAvailable = true;
  const entry = h.subject.workflowState(h.item);
  const stage = snapshot(1, 'completed').stages[0];
  stage.job.prompt = 'Run this saved stage.';
  const panel = h.subject.stageJob(h.item, stage, entry, h.holder);
  const buttons = panel.querySelectorAll('button');
  assert.ok(buttons.some((button) => button.textContent.includes('Copy request')));
  assert.ok(!buttons.some((button) => button.textContent.includes('Send to Codex')));
});

function workerSnapshot(status) {
  const value = snapshot(4, status);
  const job = value.stages[0].job;
  job.prompt = 'Run this synthetic request';
  job.execution = {
    job_id: 'worker-job-1',
    status: status === 'completed' ? 'succeeded' : status,
    attempt_count: 1,
    worker_id: 'fixture-worker',
    heartbeat_at: '2026-12-01T08:53:02Z',
    deadline: '2026-12-01T08:58:00Z',
    queue_expires_at: '2026-12-01T08:57:00Z',
    progress: 'Checking the synthetic company record',
    error: status === 'failed' ? 'Fixture process exited' : null,
  };
  return value;
}

test('worker states show their saved progress, deadlines, failures and permitted actions', () => {
  const h = harness();
  h.subject.state.dispatchAvailable = true;
  h.subject.state.dispatchMode = 'worker';
  const entry = h.subject.workflowState(h.item);
  const states = [
    ['queued', 'Waiting for a worker', 'Cancel job', true],
    ['running', 'Agent running', 'Cancel job', true],
    ['failed', 'Agent failed', 'Retry saved job', false],
    ['timed_out', 'Timed out', 'Retry saved job', false],
    ['cancelled', 'Cancelled', null, false],
    ['completed', 'Agent finished', null, false],
  ];
  for (const [status, label, action, busy] of states) {
    const stage = workerSnapshot(status).stages[0];
    const panel = h.subject.stageJob(h.item, stage, entry, h.holder);
    assert.deepEqual(
      panel.querySelectorAll('button').map((button) => button.textContent),
      action ? [action] : [],
    );
    assert.equal(panel.querySelector('.job-progress').textContent, label);
    assert.equal(Boolean(panel.querySelector('.progress-spinner')), busy);
    if (status === 'queued')
      assert.match(panel.textContent, /Queue deadline2026-12-01 08:57:00 UTC/);
    if (status === 'running') {
      assert.match(panel.textContent, /Last heartbeat2026-12-01 08:53:02 UTC/);
      assert.match(panel.textContent, /Run deadline2026-12-01 08:58:00 UTC/);
      assert.match(panel.textContent, /Checking the synthetic company record/);
    }
    if (status === 'failed') assert.match(panel.textContent, /Fixture process exited/);
  }
});

test('the job shows its recorded billing mode when available', () => {
  const h = harness();
  const entry = h.subject.workflowState(h.item);
  for (const [mode, label] of [
    ['api', 'API billing'],
    ['codex', 'Codex allowance'],
    [undefined, null],
  ]) {
    const stage = workerSnapshot('queued').stages[0];
    stage.job.execution.billing_mode = mode;
    const panel = h.subject.stageJob(h.item, stage, entry, h.holder);
    if (label) assert.ok(panel.textContent.includes('Billing' + label));
    else assert.ok(!panel.textContent.includes('Billing'));
  }
});

test('fresh views reload and poll the same saved job without dispatching or creating an attempt', async () => {
  const requests = [];
  for (const status of ['queued', 'running', 'completed']) {
    const h = harness();
    h.subject.state.dispatchMode = 'worker';
    const entry = h.subject.workflowState(h.item);
    h.subject.setAPI(async (url, body) => {
      requests.push([url, body]);
      return workerSnapshot(status);
    });
    await h.subject.loadStages(h.item, h.holder);
    await h.subject.pollCurrentStages();
    assert.equal(entry.snapshot.stages[0].job.execution.job_id, 'worker-job-1');
    assert.equal(entry.snapshot.stages[0].job.status, status);
  }
  assert.deepEqual(
    requests,
    Array.from({ length: 6 }, () => ['api/stages?record=record', undefined]),
  );
});

test('cancel and retry act once on the existing worker job and accept the returned workflow', async () => {
  for (const [initial, action, label, expected] of [
    ['running', 'cancel', 'Cancel job', 'cancelled'],
    ['timed_out', 'retry', 'Retry saved job', 'queued'],
  ]) {
    const h = harness();
    h.subject.state.dispatchMode = 'worker';
    const entry = h.subject.workflowState(h.item);
    entry.snapshot = workerSnapshot(initial);
    const writes = [];
    const current = workerSnapshot(expected);
    h.subject.setAPI(async (url, body) => {
      if (body === undefined) return current;
      writes.push([url, JSON.stringify(body)]);
      return { job: current.stages[0].job.execution, workflow: current };
    });
    const panel = h.subject.stageJob(h.item, entry.snapshot.stages[0], entry, h.holder);
    const button = panel
      .querySelectorAll('button')
      .find((control) => control.textContent === label);
    await Promise.all([button.events.click(), button.events.click()]);
    assert.deepEqual(writes, [['api/jobs/worker-job-1/' + action, '{}']]);
    assert.equal(entry.snapshot.stages[0].job.status, expected);
  }
});

test('lost queue response reconciles with a GET and never submits a second job', async () => {
  const h = harness();
  h.subject.state.dispatchMode = 'worker';
  h.subject.state.dispatchAvailable = true;
  const entry = h.subject.workflowState(h.item);
  entry.snapshot = snapshot(1, 'ready');
  let writes = 0;
  let connected = false;
  h.subject.setAPI(async (url, body) => {
    if (body !== undefined) {
      assert.equal(url, 'api/stages/dispatch');
      writes++;
    }
    if (!connected) throw new TypeError('Network interrupted');
    return workerSnapshot('running');
  });
  await h.subject.changeJob(h.item, entry.snapshot.stages[0], entry, h.holder, 'dispatch');
  assert.equal(entry.checkingStatus, true);
  assert.match(entry.error, /could not be confirmed/);
  const panel = h.subject.stageJob(h.item, entry.snapshot.stages[0], entry, h.holder);
  assert.equal(panel.querySelector('button').disabled, true);
  await new Promise((done) => setImmediate(done));
  connected = true;
  await h.subject.pollCurrentStages();
  assert.equal(entry.checkingStatus, false);
  assert.equal(entry.snapshot.stages[0].job.status, 'running');
  assert.equal(writes, 1);
});
