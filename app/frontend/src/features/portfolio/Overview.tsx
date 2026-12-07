import { useRef, useState } from 'react';
import { equityMix, type Asset, type Workbook } from './web/model.mjs';
import { groupName, units, Money, number, type View } from './presentation';

export function Overview({
  snapshot,
  onDetail,
  onView,
}: {
  snapshot: Workbook;
  onDetail: (a: Asset) => void;
  onView: (v: View) => void;
}) {
  const [filter, setFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [sort, setSort] = useState('source');
  const table = useRef<HTMLElement>(null);
  const all = snapshot.groups.flatMap((g) => g.rows);
  const matched = all.filter(
    (row) =>
      (filter === 'all' || row.asset_class === filter) &&
      [row.label, groupName(row.asset_class), row.source.sheet]
        .join(' ')
        .toLocaleLowerCase()
        .includes(search.trim().toLocaleLowerCase()),
  );
  if (sort === 'name') matched.sort((a, b) => a.label.localeCompare(b.label));
  const mix = equityMix(snapshot);
  const fx = snapshot.source_fx_rates?.find(
    (r) => r.from_currency === 'USD' && r.to_currency === 'GBP',
  );
  return (
    <>
      <div className="summary-top">
        <h2 className="section-title">Portfolio snapshot</h2>
        <p className="section-caption">Saved subtotals in their source currencies</p>
      </div>
      <div className="metric-grid">
        {snapshot.groups.map((group) => (
          <button
            key={group.id}
            className={'metric-card ' + group.id}
            onClick={() => {
              setFilter(group.id);
              table.current?.scrollIntoView({ block: 'center' });
            }}
          >
            <span className="metric-head">{groupName(group.id)}</span>
            <div className="metric-value">{number(group.original_total?.value, 0)}</div>
            <span className="metric-note">
              {group.id === 'equity'
                ? 'GBP inferred · workbook FX ' + number(fx?.rate)
                : group.id === 'crypto'
                  ? 'USD · saved subtotal'
                  : 'Currency not set'}
            </span>
          </button>
        ))}
      </div>
      <div className="overview-layout">
        <section ref={table} className="panel holdings-panel">
          <header className="panel-head">
            <div>
              <h2 className="section-title">
                Holdings &amp; balances <span className="count">{matched.length}</span>
              </h2>
            </div>
            <label className="search">
              <input
                type="search"
                value={search}
                aria-label="Search assets"
                placeholder="Find an asset…"
                onChange={(e) => setSearch(e.target.value)}
              />
            </label>
          </header>
          <div className="filters">
            {[{ id: 'all', label: 'All assets', rows: all }, ...snapshot.groups].map((g) => (
              <button
                className="filter"
                key={g.id}
                aria-pressed={filter === g.id}
                onClick={() => setFilter(g.id)}
              >
                {g.id === 'all' ? g.label : groupName(g.id)} <span>{g.rows.length}</span>
              </button>
            ))}
          </div>
          <div className="table-wrap">
            <table className="holdings-table">
              <thead>
                <tr>
                  {['Asset / account', 'Units', 'Unit price', 'Saved value'].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {matched.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <button className="asset-name" onClick={() => onDetail(a)}>
                        <strong>{a.label}</strong>
                      </button>
                    </td>
                    <td>{units(a.quantity)}</td>
                    <td>
                      <Money value={a.unit_price} code={a.price_currency} row={a} />
                    </td>
                    <td>
                      <Money value={a.value} code={a.value_currency} row={a} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!matched.length && <p className="no-holdings">No matching assets.</p>}
          <div className="panel-head">
            <p className="section-caption">Saved workbook values</p>
            <label>
              Order{' '}
              <select value={sort} onChange={(e) => setSort(e.target.value)}>
                <option value="source">Workbook</option>
                <option value="name">Asset name</option>
              </select>
            </label>
          </div>
        </section>
        <aside className="sidebar">
          <section className="net-card">
            <span className="eyebrow">Net worth</span>
            <h2 className="net-value">Not consolidated</h2>
            <p>The source combines currencies and excludes property from its total.</p>
            <button className="button" onClick={() => onView('source')}>
              Review source
            </button>
          </section>
          <section className="panel">
            <div className="panel-head">
              <h2 className="section-title">Equity mix</h2>
            </div>
            <div className="mix-body">
              {mix.length ? (
                mix.map((row) => (
                  <div className="mix-row" key={row.label}>
                    <div className="mix-line">
                      <span>{row.label}</span>
                      <span>{number(row.weight * 100, 1)}%</span>
                    </div>
                    <progress value={row.weight} max={1} aria-label={row.label + ' allocation'} />
                  </div>
                ))
              ) : (
                <p>Allocation unavailable until currency inputs are complete.</p>
              )}
              <p className="mini-note">
                Using the workbook’s fixed conversion rate {number(fx?.rate)}.
              </p>
            </div>
          </section>
          <button className="button secondary" onClick={() => onView('plan')}>
            Open annual plan
          </button>
        </aside>
      </div>
    </>
  );
}
