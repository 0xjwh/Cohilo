import './references.css';
import { useEffect, useState, useSyncExternalStore } from 'react';
import { createPortal } from 'react-dom';
import type { paths } from '../../api/generated';
import { api, errorMessage, type JsonResponse } from '../../shared/http';

// The legacy library endpoint returns full versioned Hub records. The picker reads this subset.
interface HubItem {
  id: string;
  revision: number;
  source: { title: string };
}
const collection = '/api/valuation/records/{record_id}/hub-links';
type LinksAPI = paths[typeof collection];
type UnpinAPI = paths['/api/valuation/records/{record_id}/hub-links/{hub_id}/{revision}']['delete'];
type LinkList = JsonResponse<LinksAPI['get']>;
type Reference = LinkList['links'][number];
type Pin = LinksAPI['post']['requestBody']['content']['application/json'];

const evidencePanel = () => document.querySelector<HTMLElement>('[data-valuation-evidence]');
function subscribeSelection(notify: () => void) {
  const element = document.getElementById('workspace');
  const observer = new MutationObserver(notify);
  if (element) observer.observe(element, { childList: true });
  return () => observer.disconnect();
}

export function ReferencePanel() {
  const panel = useSyncExternalStore(subscribeSelection, evidencePanel);
  const record = panel?.dataset.valuationEvidence;
  return panel && record
    ? createPortal(<RecordReferences key={record} record={record} />, panel)
    : null;
}

function RecordReferences({ record }: { record: string }) {
  const endpoint = collection.replace('{record_id}', encodeURIComponent(record));
  const [links, setLinks] = useState<Reference[]>([]);
  const [library, setLibrary] = useState<HubItem[] | null>(null);
  const [selected, setSelected] = useState('');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError('');
    api<LinkList>(endpoint, { signal: controller.signal })
      .then((result) => setLinks(result.links))
      .catch((err) => {
        if (!controller.signal.aborted) setError(errorMessage(err));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [endpoint, retry]);

  async function choose() {
    setBusy(true);
    setError('');
    try {
      setLibrary((await api<{ items: HubItem[] }>('/hub/api/library')).items);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  async function update(remove?: Reference) {
    const item = library?.find((r) => r.id === selected);
    if (!remove && !item) return;
    setBusy(true);
    setError('');
    try {
      const result = remove
        ? await api<JsonResponse<UnpinAPI>>(
            endpoint + '/' + encodeURIComponent(remove.hub_id) + '/' + remove.revision,
            { method: 'DELETE' },
          )
        : await api<JsonResponse<LinksAPI['post']>>(endpoint, {
            method: 'POST',
            body: JSON.stringify({ hub_id: item!.id, revision: item!.revision } satisfies Pin),
          });
      setLinks(result.links);
      setSelected('');
      if (!remove) setLibrary(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card reference-panel" aria-labelledby="linked-reading">
      <h2 id="linked-reading" className="panel-title">
        Linked reading
      </h2>
      <p>
        Pin a saved Information Hub revision as context for this record. Readiness uses Valuation
        Desk’s financial evidence.
      </p>
      {loading ? (
        <p role="status">Loading linked reading…</p>
      ) : links.length > 0 ? (
        <ul>
          {links.map((link) => (
            <li key={link.hub_id + ':' + link.revision}>
              <div>
                <strong>{link.title}</strong> <small>Revision {link.revision}</small>
              </div>
              {link.author && <p>{link.author}</p>}
              {link.linked_at && (
                <small>
                  Linked{' '}
                  <time dateTime={link.linked_at}>{new Date(link.linked_at).toLocaleString()}</time>
                </small>
              )}
              <p>{link.summary}</p>
              {link.weight !== null && (
                <p>
                  Your belief weight: {link.weight}
                  {link.weight_reason && ' · ' + link.weight_reason}
                </p>
              )}
              <div className="reference-actions">
                <a
                  href={
                    '/hub/api/records/' +
                    encodeURIComponent(link.hub_id) +
                    '?revision=' +
                    link.revision
                  }
                  target="_blank"
                  rel="noreferrer"
                >
                  View saved revision
                </a>
                {link.url && /^https?:\/\//i.test(link.url) && (
                  <a href={link.url} target="_blank" rel="noreferrer">
                    Original source
                  </a>
                )}
                <button
                  type="button"
                  className="secondary"
                  aria-label={'Unlink ' + link.title + ' revision ' + link.revision}
                  disabled={busy}
                  onClick={() => update(link)}
                >
                  Unlink
                </button>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        !error && <p>No saved reading linked yet.</p>
      )}
      {error && (
        <p role="alert">
          {error}{' '}
          <button type="button" onClick={() => setRetry((n) => n + 1)}>
            Retry
          </button>
        </p>
      )}
      {library === null ? (
        <button className="secondary" disabled={busy || loading} onClick={choose}>
          Link a saved source
        </button>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            update();
          }}
        >
          <label>
            Information Hub source{' '}
            <select value={selected} onChange={(e) => setSelected(e.target.value)}>
              <option value="">Choose a saved revision</option>
              {library.map((item) => (
                <option
                  key={item.id}
                  value={item.id}
                  disabled={links.some((r) => r.hub_id === item.id && r.revision === item.revision)}
                >
                  {item.source.title} · revision {item.revision}
                </option>
              ))}
            </select>
          </label>
          <button className="primary" disabled={busy || !selected}>
            Link revision
          </button>
          <button
            className="secondary"
            type="button"
            disabled={busy}
            onClick={() => setLibrary(null)}
          >
            Cancel
          </button>
        </form>
      )}
    </section>
  );
}
