import { Fragment } from 'react';
import type { Workbook } from './web/model.mjs';
import { number } from './presentation';

export function SourceNotes({ snapshot }: { snapshot: Workbook }) {
  return (
    <div className="source-layout">
      <section className="panel">
        <div className="panel-head">
          <h2 className="section-title">Source notes</h2>
        </div>
        <div className="source-list">
          {snapshot.issues.map((issue) => (
            <article className="source-item" key={issue.id}>
              <div>
                <h3>{issue.title ?? issue.id.replaceAll('_', ' ')}</h3>
                <p>{issue.message ?? issue.detail}</p>
                {issue.source_cells?.length ? (
                  <small>{issue.source_cells.join(' · ')}</small>
                ) : null}
              </div>
            </article>
          ))}
        </div>
      </section>
      <aside className="source-sidebar">
        <section className="panel source-card">
          <h2 className="section-title">Your original workbook</h2>
          <dl>
            {Object.entries({
              File: snapshot.source.filename,
              Imported: snapshot.source.imported_date,
              'Quote date': 'Not supplied',
              'Working currency': 'Not confirmed',
              SHA256: snapshot.source.sha256,
            }).map(([k, v]) => (
              <Fragment key={k}>
                <dt>{k}</dt>
                <dd className={k === 'SHA256' ? 'hash' : undefined}>{v}</dd>
              </Fragment>
            ))}
          </dl>
        </section>
        <section className="panel original-totals">
          <div className="panel-head">
            <h2 className="section-title">Original summary</h2>
          </div>
          <p>Mixed currencies, as saved in the source.</p>
          <table>
            <thead>
              <tr>
                <th>Source</th>
                <th>Saved value</th>
              </tr>
            </thead>
            <tbody>
              {snapshot.original_summary?.map((row) => (
                <tr key={row.sheet + row.cell}>
                  <td>
                    {row.label}
                    <small>
                      {row.sheet}!{row.cell}
                    </small>
                  </td>
                  <td>{number(row.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </aside>
    </div>
  );
}
