import test from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';
import { readFile } from 'node:fs/promises';

const load = async (file) => {
  const { outputFiles } = await build({
    entryPoints: [file],
    bundle: true,
    format: 'esm',
    platform: 'node',
    write: false,
  });
  return import(
    'data:text/javascript;base64,' + Buffer.from(outputFiles[0].text).toString('base64')
  );
};

test('each supported section has a deep link and a locally built screen', async () => {
  const { routeFor } = await load('src/route.ts');
  for (const [path, key] of Object.entries({
    '/dashboard/': 'dashboard',
    '/hub/': 'hub',
    '/valuation/': 'valuation',
    '/trading/': 'trading',
    '/portfolio/': 'portfolio',
    '/dashboard/configurations/': 'configurations',
  })) {
    assert.equal(routeFor(path).screen, key);
    assert.ok((await readFile('dist/assets/screen-' + key + '.css')).length);
  }
  assert.equal(routeFor('/hub/api/library'), null);
});
test('legacy draft imports preserve explicit zeros and reject mismatched snapshots or discarded inputs', async () => {
  const { DRAFT_FORMAT, readDraftFile, readLegacyDraft } = await load(
    'src/features/portfolio/draftFile.ts',
  );
  const snapshot = {
    source: { sha256: 'a'.repeat(64) },
    planningYears: [2030],
    groups: [{ rows: [{ id: 'debt', asset_class: 'debt' }] }],
  };
  const draft = { 2030: { debt: { quantity: 0, unit_price: -5 } } };
  const file = { format: DRAFT_FORMAT, fingerprint: snapshot.source.sha256, draft };
  assert.deepEqual(readDraftFile(JSON.stringify(file), snapshot), draft);
  assert.throws(() =>
    readDraftFile(JSON.stringify({ ...file, fingerprint: 'b'.repeat(64) }), snapshot),
  );
  assert.throws(() => readLegacyDraft({ 2031: {} }, snapshot));
  assert.throws(() =>
    readLegacyDraft({ 2030: { debt: { quantity: 1, unit_price: 5 } } }, snapshot),
  );
  assert.throws(() =>
    readLegacyDraft({ 2030: { other: { quantity: 0, unit_price: 0 } } }, snapshot),
  );
});
