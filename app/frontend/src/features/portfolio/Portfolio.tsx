import './planning.css';
import { useEffect, useRef, useState } from 'react';
import { api, errorMessage } from '../../shared/http';
import { validatedDraft } from './web/model.mjs';
import type { Asset, Draft, Snapshot, Workbook } from './web/model.mjs';
import { AnnualPlan } from './AnnualPlan';

import { groupName, groupOrder, type View } from './presentation';
import { Overview } from './Overview';
import { SourceNotes } from './SourceNotes';
import { AssetDetails } from './AssetDetails';
import { draftPath, type DraftRequest, type SavedDraft, type UpdatedDraft } from './draftFile';

export function Portfolio() {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [problem, setProblem] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    setProblem('');
    api<Snapshot>('/portfolio/api/portfolio', { signal: c.signal })
      .then(setSnapshot)
      .catch((e) => {
        if (!c.signal.aborted) setProblem(errorMessage(e));
      });
    return () => c.abort();
  }, [attempt]);
  if (problem)
    return (
      <main>
        <h1>Portfolio unavailable</h1>
        <p role="alert">{problem}</p>
        <button onClick={() => setAttempt((n) => n + 1)}>Retry</button>
      </main>
    );
  if (!snapshot)
    return (
      <main aria-busy="true">
        <h1>Portfolio</h1>
        <p>Loading your portfolio snapshot…</p>
      </main>
    );
  if (!snapshot.source || snapshot.status === 'empty' || !snapshot.groups.length)
    return (
      <main>
        <h1>Portfolio</h1>
        <section className="panel empty">
          <h2>No portfolio snapshot yet</h2>
          <p>Import a workbook snapshot to view holdings and start an annual plan.</p>
        </section>
      </main>
    );
  return (
    <WorkbookView
      snapshot={{
        ...snapshot,
        source: snapshot.source,
        groups: [...snapshot.groups].sort(
          (a, b) => groupOrder.indexOf(a.id) - groupOrder.indexOf(b.id),
        ),
      }}
    />
  );
}

function WorkbookView({ snapshot }: { snapshot: Workbook }) {
  const [view, setView] = useState<View>('overview');
  const [detail, setDetail] = useState<Asset | 'workbook' | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const planForm = useRef<HTMLFormElement>(null);
  const [draft, setDraft] = useState<Draft>({});
  const [saved, setSaved] = useState<SavedDraft>();
  const [draftError, setDraftError] = useState('');
  const [dirty, setDirty] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const fingerprint = snapshot.source.sha256;
  const draftUrl = draftPath + '?fingerprint=' + encodeURIComponent(fingerprint);
  useEffect(() => {
    const c = new AbortController();
    setDraftError('');
    api<SavedDraft>(draftUrl, { signal: c.signal })
      .then((data) => {
        setSaved(data);
        setDraft(data.draft);
      })
      .catch((e) => {
        if (!c.signal.aborted) setDraftError(errorMessage(e));
      });
    return () => c.abort();
  }, [draftUrl, attempt]);
  useEffect(() => {
    if (!dirty) return;
    function preventLoss(e: BeforeUnloadEvent) {
      e.preventDefault();
      e.returnValue = '';
    }
    window.addEventListener('beforeunload', preventLoss);
    return () => window.removeEventListener('beforeunload', preventLoss);
  }, [dirty]);
  useEffect(() => {
    if (detail && !dialog.current?.open) dialog.current?.showModal();
  }, [detail]);
  const selectView = (next: View) => {
    if (view !== 'plan' || !planForm.current || planForm.current.reportValidity()) setView(next);
  };
  const rows = snapshot.groups.flatMap((g) => g.rows);
  return (
    <main id="main" tabIndex={-1}>
      <header className="page-heading">
        <div>
          <div className="eyebrow">Personal finances</div>
          <h1>Portfolio</h1>
          <p className="intro">Holdings and annual plans</p>
        </div>
        <button
          type="button"
          className="button secondary"
          id="source-button"
          onClick={() => setDetail('workbook')}
        >
          {snapshot.source.filename}
        </button>
      </header>
      <div className="context-line">
        <span className="snapshot-label">Workbook snapshot</span>
        <span>Imported {snapshot.source.imported_date}</span>
        <span className="context-note">Saved prices · quote date not supplied</span>
      </div>
      <nav className="view-tabs" aria-label="Portfolio views">
        {(['overview', 'plan', 'source'] as const).map((key, i) => (
          <button
            key={key}
            data-view={key}
            aria-current={view === key ? 'page' : undefined}
            onClick={() => selectView(key)}
          >
            {['Overview', 'Annual plan', 'Source notes'][i]}{' '}
            {key === 'source' && <span className="count">{snapshot.issues.length}</span>}
          </button>
        ))}
      </nav>
      <div id="app">
        <div hidden={view !== 'overview'}>
          <Overview snapshot={snapshot} onDetail={setDetail} onView={selectView} />
        </div>
        {view === 'source' && <SourceNotes snapshot={snapshot} />}
        <div hidden={view !== 'plan'}>
          {draftError ? (
            <section className="panel empty">
              <p role="alert">{draftError}</p>
              <button onClick={() => setAttempt((a) => a + 1)}>Retry saved draft</button>
            </section>
          ) : !saved ? (
            <p role="status">Loading saved draft…</p>
          ) : (
            <AnnualPlan
              snapshot={snapshot}
              formRef={planForm}
              draft={draft}
              saved={saved}
              dirty={dirty}
              onEdit={(next) => {
                setDraft(next);
                setDirty(true);
              }}
              onRevert={() => {
                setDraft(saved.draft);
                setDirty(false);
              }}
              onSave={async () => {
                const result = await api<UpdatedDraft>(draftUrl, {
                  method: 'PUT',
                  body: JSON.stringify({
                    revision: saved.revision,
                    draft: validatedDraft(draft, snapshot),
                  } satisfies DraftRequest),
                });
                setSaved(result);
                setDraft(result.draft);
                setDirty(false);
              }}
            />
          )}
        </div>
      </div>
      <dialog
        id="detail"
        ref={dialog}
        aria-labelledby="detail-title"
        onClose={() => setDetail(null)}
        onClick={(e) => {
          if (e.target === dialog.current) dialog.current.close();
        }}
      >
        <div className="dialog-header">
          <span className="eyebrow">
            {detail === 'workbook' ? 'Workbook source' : detail && groupName(detail.asset_class)}
          </span>
          <button
            className="icon-button"
            onClick={() => dialog.current?.close()}
            aria-label="Close details"
          >
            ×
          </button>
        </div>
        {detail === 'workbook' ? (
          <>
            <h2 id="detail-title">{snapshot.source.filename}</h2>
            <p>Imported {snapshot.source.imported_date}</p>
            <p>
              {rows.length} rows across {snapshot.groups.length} asset groups.
            </p>
            <p>Quote dates were not supplied. The original workbook is read-only.</p>
            <p className="hash">{fingerprint}</p>
          </>
        ) : (
          detail && <AssetDetails asset={detail} draft={draft} years={snapshot.planningYears} />
        )}
      </dialog>
    </main>
  );
}
