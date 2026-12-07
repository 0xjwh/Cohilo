import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const origin = 'http://127.0.0.1:8790';
const fingerprint = 'a'.repeat(64);
const record = 'b'.repeat(24);
const hubID = 'ih_' + 'c'.repeat(24);
const tags = { domain: [], field: [], subject: [], topic: [], focus: [] };
const hubItem = {
  id: hubID,
  revision: 3,
  source: {
    title: 'Synthetic source',
    url: 'https://example.org/fixture',
    author: 'Fixture publisher',
    text: 'Fixture text',
    kind: 'article',
    accessed_at: '2026-01-01',
    coverage: 'full',
    limitations: [],
  },
  summary: 'Fixture summary',
  weight: 0,
  weight_reason: 'Mixed evidence',
  suggested_tags: tags,
  reviewed_tags: null,
  attachments: [],
};
const row = {
  id: 'stock',
  label: 'Fixture UK equity',
  asset_class: 'equity',
  quantity: 35,
  unit_price: 400,
  value: 140,
  price_currency: 'GBX',
  value_currency: 'GBP',
  source: { sheet: 'Equity', row: 11, cells: { value: 'D11' } },
  formulas: { value: 'B11*C11/100' },
};
const snapshot = {
  source: { sha256: fingerprint, filename: 'fixture.xlsx', imported_date: '2026-01-01' },
  groups: [{ id: 'equity', original_total: { value: 140 }, rows: [row] }],
  planningYears: [2030, 2031],
  source_fx_rates: [{ from_currency: 'USD', to_currency: 'GBP', rate: 0.75 }],
  original_summary: [],
  issues: [],
};
const rules = {
  chart_context_days: 7,
  max_risk_fraction: 0.01,
  minimum_reward_risk: 2,
  maximum_leverage: 10,
  starting_balance: 10000,
  strategies: [],
  patterns: [],
  sessions: [],
  moods: [],
  mistakes: [],
  symbols: [],
  leverage_caps: [],
};
const research = {
  id: record,
  run_id: 'fixture',
  title: 'Fixture request',
  date: '2026-01-01',
  status: 'pending',
  ticker: 'TEST',
  kind: 'request',
  summary: 'Fixture',
  metrics: [],
  periods: [],
  details: [],
  files: [],
};

const monitor = {
  id: 'fixture-monitor',
  title: 'Synthetic inflation monitor with a descriptive title',
  kind: 'metric',
  status: 'ok',
  position: { x: 24, y: 24 },
  config: { interval_minutes: 1440, anchor: 'Annual inflation', unit: '%' },
  sources: [{ url: 'https://example.org/fixture/inflation', label: 'Fixture publisher' }],
  latest: {
    value: 3.2,
    unit: '%',
    period: 'January 2026',
    url: 'https://example.org/fixture/inflation',
    label: 'Fixture publisher',
  },
};
const trade = {
  id: 'fixture-trade',
  symbol: 'TEST',
  status: 'planned',
  direction: 'long',
  strategy: 'Synthetic trading strategy',
  pattern: 'Breakout with confirmation',
  entry_time: '2026-01-01T12:00:00Z',
  entry_price: 100,
  stop_loss: 95,
  take_profit: 115,
  thesis: 'Synthetic evidence for browser layout verification.',
  calculations: { risk_budget: 100 },
};

async function installFixtures(context, { beforeBillingSave } = {}) {
  let saved = { fingerprint, revision: 0, draft: {} };
  let billing = { use_api: false, revision: 0 };
  let links = [];
  await context.route('**/*', async (route) => {
    const req = route.request(),
      url = new URL(req.url()),
      path = url.pathname;
    assert.equal(url.origin, origin);
    const json = (data) => route.fulfill({ json: data });
    if (path.startsWith('/assets/')) {
      assert.match(path, /^\/assets\/[a-z-]+\.(js|css)$/);
      const type = path.endsWith('.css') ? 'text/css' : 'text/javascript';
      return route.fulfill({ body: await readFile('dist' + path), contentType: type });
    }
    if (req.isNavigationRequest())
      return route.fulfill({ body: await readFile('dist/index.html'), contentType: 'text/html' });
    if (path === '/api/settings/agent-execution') {
      if (req.method() === 'PUT') {
        const body = req.postDataJSON();
        if (beforeBillingSave) await beforeBillingSave();
        assert.deepEqual(Object.keys(body).sort(), ['expected_revision', 'use_api']);
        assert.equal(typeof body.use_api, 'boolean');
        if (body.expected_revision !== billing.revision)
          return route.fulfill({ status: 409, json: { detail: 'Stale settings revision.' } });
        billing = { use_api: body.use_api, revision: billing.revision + 1 };
      } else {
        assert.equal(req.method(), 'GET');
      }
      return json(billing);
    }
    if (path === '/dashboard/api/board') return json({ monitors: [monitor], notifications: [] });
    if (path === '/dashboard/api/configurations')
      return json({
        configurations: [{ id: monitor.id, status: monitor.status, definition: monitor }],
      });
    if (path === '/hub/api/library')
      return json({ items: [hubItem], taxonomy: { tags_by_level: tags, all_tags: [] } });
    if (path === '/trading/api/state')
      return json({
        rules,
        trades: [trade],
        issues: [],
        formula_catalog: [],
        agent_available: false,
      });
    if (path === '/trading/api/chart')
      return json({
        bars: [
          { time: '2026-01-01', open: 100, high: 104, low: 98, close: 102 },
          { time: '2026-01-02', open: 102, high: 107, low: 101, close: 106 },
        ],
        source: { currency: 'USD', provider: 'Synthetic prices' },
        issues: [],
      });
    if (path === '/valuation/api/workspace')
      return json({ records: [research], chatAvailable: false, dispatchAvailable: false });
    if (path === '/portfolio/api/portfolio') return json(snapshot);
    if (path === '/portfolio/api/draft') {
      if (req.method() === 'PUT') {
        const data = req.postDataJSON();
        assert.equal(data.revision, saved.revision);
        saved = { fingerprint, revision: saved.revision + 1, draft: data.draft };
      }
      return json(saved);
    }
    if (path.startsWith('/api/valuation/records/' + record + '/hub-links')) {
      if (req.method() === 'POST') {
        assert.deepEqual(req.postDataJSON(), { hub_id: hubID, revision: 3 });
        links = [
          {
            hub_id: hubID,
            revision: 3,
            title: hubItem.source.title,
            author: hubItem.source.author,
            summary: hubItem.summary,
            weight: 0,
            weight_reason: 'Mixed evidence',
            url: hubItem.source.url,
            role: 'attributed_context',
          },
        ];
      } else if (req.method() === 'DELETE') {
        assert.ok(path.endsWith('/' + hubID + '/3'));
        links = [];
      }
      return json({ links });
    }
    return route.fulfill({
      status: 404,
      json: { detail: 'Unimplemented browser fixture ' + path },
    });
  });
  return {
    get saved() {
      return saved;
    },
  };
}

export { origin, fingerprint, record, hubID, hubItem, installFixtures };
