import { targetValue, type Asset, type Draft } from './web/model.mjs';
import { currency, number, units } from './presentation';

export function AssetDetails({
  asset,
  draft,
  years,
}: {
  asset: Asset;
  draft: Draft;
  years: number[];
}) {
  const fields = [
    ['Units', units(asset.quantity)],
    ['Unit price', number(asset.unit_price) + ' ' + (asset.price_currency ?? '')],
    ['Currency', currency(asset.value_currency, asset)],
    ['Quote date', 'Not supplied'],
    ['Source value', asset.source.sheet + '!' + (asset.source.cells?.value ?? '—')],
    [
      'Future plan',
      years.filter((y) => targetValue(asset, draft[y]?.[asset.id]) !== null).length +
        ' years entered',
    ],
  ];
  return (
    <>
      <h2 id="detail-title">{asset.label}</h2>
      <p className="section-caption">
        {asset.source.sheet} · row {asset.source.row}
      </p>
      <div className="detail-value">
        {number(asset.value)} <small>{asset.value_currency}</small>
      </div>
      <dl className="detail-grid">
        {fields.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      <p className="detail-note">
        {asset.currency_basis}{' '}
        {asset.price_currency === 'GBX' &&
          'London prices are in pence and position values in pounds.'}
      </p>
      <details>
        <summary>Inspect original formulas</summary>
        {Object.entries(asset.formulas ?? {}).map(([label, formula]) => (
          <div key={label}>
            <p>{label}</p>
            <code className="formula">={formula}</code>
          </div>
        ))}
        {!Object.keys(asset.formulas ?? {}).length && <p>This row contains saved values.</p>}
      </details>
    </>
  );
}
