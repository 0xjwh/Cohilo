import assert from 'node:assert/strict';
import { targetValue, equityMix, validatedDraft } from '../web/model.mjs';
const stock = { id: 'stock', asset_class: 'equity', price_currency: 'USD' };
assert.equal(targetValue(stock, { quantity: null, unit_price: 50 }), null);
assert.equal(targetValue(stock, { quantity: 0, unit_price: 50 }), 0);
assert.equal(targetValue(stock, { quantity: 2, unit_price: 50 }), 100);
assert.equal(targetValue(stock, { quantity: 2, unit_price: -50 }), null);
assert.equal(
  targetValue({ ...stock, price_currency: 'GBX' }, { quantity: 35, unit_price: 456 }),
  159.6,
);
assert.equal(targetValue({ asset_class: 'debt' }, { quantity: 1, unit_price: -1200 }), -1200);
assert.equal(targetValue({ asset_class: 'debt' }, { quantity: 1, unit_price: 1200 }), null);
assert.equal(targetValue(stock, { quantity: Infinity, unit_price: 50 }), null);
const snapshot = {
  planningYears: [2026, 2027],
  groups: [
    {
      id: 'equity',
      original_total: { value: 175 },
      rows: [
        { ...stock, label: 'US', value: 100, value_currency: 'USD', source: { row: 2 } },
        {
          id: 'uk',
          label: 'UK',
          asset_class: 'equity',
          price_currency: 'GBX',
          value: 100,
          value_currency: 'GBP',
          source: { row: 11 },
        },
      ],
    },
  ],
  source_fx_rates: [{ from_currency: 'USD', to_currency: 'GBP', rate: 0.75 }],
};
const mix = equityMix(snapshot);
assert.equal(mix.length, 2);
assert.equal(mix[0].label, 'UK');
assert.equal(
  mix.reduce((sum, row) => sum + row.value, 0),
  175,
);
assert.equal(
  mix.reduce((sum, row) => sum + row.weight, 0),
  1,
);
const bad = structuredClone(snapshot);
bad.groups[0].rows[0].value_currency = null;
assert.deepEqual(equityMix(bad), []);
const inconsistent = structuredClone(snapshot);
inconsistent.groups[0].original_total.value = 176;
assert.deepEqual(equityMix(inconsistent), []);
assert.deepEqual(
  validatedDraft(
    {
      2026: { stock: { quantity: 0, unit_price: 50 }, unknown: { quantity: 1, unit_price: 9 } },
      2040: { stock: { quantity: 1, unit_price: 50 } },
    },
    snapshot,
  ),
  { 2026: { stock: { quantity: 0, unit_price: 50 } } },
);
assert.deepEqual(validatedDraft({ 2026: { stock: { quantity: '1', unit_price: 50 } } }, snapshot), {
  2026: { stock: { quantity: null, unit_price: 50 } },
});
console.log(
  'Portfolio calculation checks passed: blank/zero, GBX, liabilities, invalid inputs, source FX and draft isolation.',
);
