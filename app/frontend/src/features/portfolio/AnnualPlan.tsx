import { Fragment, useRef, useState, type RefObject } from 'react';
import { downloadDraft, legacyKey, targetValue } from './web/model.mjs';
import type { Asset, Draft, PlanEntry, Snapshot } from './web/model.mjs';
import { groupName, Money, units } from './presentation';
import { errorMessage } from '../../shared/http';
import { type SavedDraft, readDraftFile, readLegacyDraft } from './draftFile';

interface Props {
  snapshot: Snapshot;
  draft: Draft;
  saved: SavedDraft;
  dirty: boolean;
  formRef: RefObject<HTMLFormElement | null>;
  onSave: () => Promise<void>;
  onEdit: (value: Draft) => void;
  onRevert: () => void;
}

export function AnnualPlan({
  snapshot,
  draft,
  saved,
  dirty,
  formRef,
  onSave,
  onEdit,
  onRevert,
}: Props) {
  const [year, setYear] = useState(snapshot.planningYears[0]);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState('');
  const [generation, setGeneration] = useState(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const fingerprint = saved.fingerprint;
  const [legacy] = useState(() => {
    try {
      return localStorage.getItem(legacyKey(fingerprint));
    } catch {
      return null;
    }
  });
  const rows = snapshot.groups.flatMap((g) => g.rows);
  const planned = (y: number) =>
    rows.filter((row) => targetValue(row, draft[y]?.[row.id]) !== null).length;
  function edit(row: Asset, field: keyof PlanEntry, value: number | null) {
    const entry = draft[year]?.[row.id] ?? { quantity: null, unit_price: null };
    setStatus('');
    onEdit({ ...draft, [year]: { ...draft[year], [row.id]: { ...entry, [field]: value } } });
  }
  function loadDraft(value: Draft) {
    onEdit(value);
    setGeneration((n) => n + 1);
    setError('');
    setStatus('Draft imported for review. Save to add a workspace revision.');
  }
  const exportDraft = () => {
    if (!formRef.current?.reportValidity()) return;
    downloadDraft(snapshot, draft);
  };
  async function save() {
    if (busy || !formRef.current?.reportValidity()) return;
    setBusy(true);
    setError('');
    setStatus('');
    try {
      await onSave();
      setStatus('Annual plan saved.');
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }
  const reload = () => {
    if (
      !dirty ||
      window.confirm(
        'Load the saved plan and discard unsaved changes? Export a copy first to keep them.',
      )
    ) {
      onRevert();
      setGeneration((n) => n + 1);
      setStatus('Unsaved changes reverted.');
      setError('');
    }
  };
  return (
    <>
      <div className="year-strip" aria-label="Planning year">
        {snapshot.planningYears.map((y) => (
          <button
            className="year-button"
            key={y}
            aria-pressed={year === y}
            onClick={() => {
              if (formRef.current?.reportValidity()) setYear(y);
            }}
          >
            <strong>{y}</strong>
            <small>{planned(y) ? planned(y) + ' entries planned' : 'Not planned'}</small>
          </button>
        ))}
      </div>
      <div className="plan-heading">
        <div>
          <h2>{year} annual plan</h2>
          <p>Quantities and prices use each holding’s source currency.</p>
        </div>
        <span id="save-state" className="plan-save-state">
          {dirty
            ? 'Unsaved changes'
            : saved.revision
              ? 'Saved revision ' + saved.revision
              : 'No saved plan yet'}
        </span>
      </div>
      <form
        id="plan-form"
        ref={formRef}
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <fieldset className="plan-fields" disabled={busy}>
          <section className="panel">
            <div className="table-wrap">
              <table className="plan-table">
                <thead>
                  <tr>
                    {[
                      'Asset / account',
                      'Current units',
                      'Planned units',
                      'Expected unit price',
                      'Planned value',
                    ].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody key={year + ':' + generation}>
                  {snapshot.groups.map((group) => (
                    <Fragment key={group.id}>
                      <tr className="group-heading">
                        <td colSpan={5}>
                          {groupName(group.id)} <small>{group.rows.length} entries</small>
                        </td>
                      </tr>
                      {group.rows.map((row) => {
                        const entry = draft[year]?.[row.id];
                        const value = targetValue(row, entry);
                        return (
                          <tr key={row.id}>
                            <td>
                              <strong>{row.label}</strong>
                            </td>
                            <td>{units(row.quantity)}</td>
                            {(['quantity', 'unit_price'] as const).map((field) => {
                              const debtPrice =
                                field === 'unit_price' && row.asset_class === 'debt';
                              return (
                                <td key={field}>
                                  <input
                                    type="number"
                                    step="any"
                                    min={debtPrice ? -1e15 : 0}
                                    max={debtPrice ? 0 : 1e15}
                                    placeholder="Not set"
                                    aria-label={
                                      row.label +
                                      (field === 'quantity'
                                        ? ' planned units in '
                                        : ' expected unit price in ') +
                                      year
                                    }
                                    defaultValue={entry?.[field] ?? ''}
                                    onChange={(e) =>
                                      edit(
                                        row,
                                        field,
                                        Number.isFinite(e.target.valueAsNumber)
                                          ? e.target.valueAsNumber
                                          : null,
                                      )
                                    }
                                  />
                                  {field === 'unit_price' && (
                                    <span className="currency-label">
                                      {row.price_currency === 'GBX'
                                        ? 'GBX (pence)'
                                        : debtPrice
                                          ? 'Negative balance or zero'
                                          : (row.price_currency ?? 'Currency not set')}
                                    </span>
                                  )}
                                </td>
                              );
                            })}
                            <td className="target">
                              {value === null ? (
                                <span className="unplanned">Not planned</span>
                              ) : (
                                <Money value={value} code={row.value_currency} row={row} />
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </fieldset>
        <div className="plan-actions">
          <p>
            <strong>{planned(year)}</strong> of {rows.length} entries planned.
          </p>
          <div className="buttons">
            <button
              className="button secondary"
              type="button"
              onClick={reload}
              disabled={busy || !dirty}
            >
              Revert unsaved changes
            </button>
            <button className="button primary" disabled={busy || !dirty}>
              {busy ? 'Saving…' : 'Save draft'}
            </button>
          </div>
        </div>
      </form>
      <div className="draft-files">
        <button className="button secondary" onClick={exportDraft}>
          Export draft
        </button>
        <button
          className="button secondary"
          disabled={busy}
          onClick={() => fileInput.current?.click()}
        >
          Import draft file
        </button>
        {legacy !== null && (
          <button
            className="button secondary"
            disabled={busy}
            onClick={() => {
              try {
                loadDraft(readLegacyDraft(JSON.parse(legacy), snapshot));
              } catch (e) {
                setError(errorMessage(e));
              }
            }}
          >
            Load draft from this browser
          </button>
        )}
        <input
          ref={fileInput}
          type="file"
          accept="application/json,.json"
          hidden
          onChange={async (e) => {
            const file = e.target.files?.[0];
            e.target.value = '';
            if (!file) return;
            try {
              if (file.size > 4 * 1024 * 1024) throw new Error('Draft file exceeds 4 MiB.');
              loadDraft(readDraftFile(await file.text(), snapshot));
            } catch (err) {
              setError(errorMessage(err));
            }
          }}
        />
      </div>
      {error && <p role="alert">{error}</p>}
      <p role="status">{status}</p>
    </>
  );
}
