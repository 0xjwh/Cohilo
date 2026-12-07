import { useEffect, useState, type RefObject } from 'react';
import type { paths } from '../api/generated';
import { api, ApiError, type JsonResponse } from './http';

const endpoint = '/api/settings/agent-execution';
type SettingsAPI = paths[typeof endpoint];
type Preferences = JsonResponse<SettingsAPI['get']>;
type Update = SettingsAPI['put']['requestBody']['content']['application/json'];
type State =
  | { status: 'loading' }
  | { status: 'ready' | 'saving' | 'saved'; preference: Preferences }
  | { status: 'error'; message: string };

export function AgentExecutionSettings({
  pendingSave,
}: {
  pendingSave: RefObject<Promise<unknown> | null>;
}) {
  const [state, setState] = useState<State>({ status: 'loading' });
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function load() {
      setState({ status: 'loading' });
      try {
        // Reopening the dialog can race a save started before it was closed.
        if (pendingSave.current) await pendingSave.current.catch(() => {});
        if (signal.aborted) return;
        const preference = await api<Preferences>(endpoint, { signal });
        if (!signal.aborted) setState({ status: 'ready', preference });
      } catch {
        if (!signal.aborted)
          setState({ status: 'error', message: 'Could not load the workspace billing setting.' });
      }
    }
    void load();
    return () => controller.abort();
  }, [pendingSave, reload]);

  async function save(useApi: boolean) {
    if (state.status !== 'ready' && state.status !== 'saved') return;
    const { preference } = state;
    setState({ status: 'saving', preference });
    const body: Update = { use_api: useApi, expected_revision: preference.revision };
    const request = api<JsonResponse<SettingsAPI['put']>>(endpoint, {
      method: 'PUT',
      body: JSON.stringify(body),
    });
    pendingSave.current = request;
    try {
      setState({ status: 'saved', preference: await request });
    } catch (error) {
      const message =
        error instanceof ApiError && error.status === 409
          ? 'The billing setting changed in another session. Reload it before choosing again.'
          : 'Could not confirm the billing change. Reload to check the saved setting.';
      setState({ status: 'error', message });
    } finally {
      pendingSave.current = null;
    }
  }

  const preference = 'preference' in state ? state.preference : null;
  return (
    <section className="workspace-billing" aria-label="Background agent billing">
      <label>
        <input
          type="checkbox"
          aria-describedby="workspace-billing-description"
          ref={(checkbox) => {
            if (checkbox) checkbox.indeterminate = !preference;
          }}
          checked={preference?.use_api ?? false}
          disabled={!preference}
          aria-disabled={state.status === 'saving' || !preference}
          onChange={(event) => void save(event.target.checked)}
        />
        Use API billing
      </label>
      <p id="workspace-billing-description">
        New background agent jobs across the workspace use your signed-in Codex allowance by
        default. Turn this on to use the worker’s OpenAI API account. These jobs require a
        configured API key. Queued and running jobs keep their billing mode.
      </p>
      <div role="status">
        {state.status === 'loading' && 'Loading billing setting…'}
        {state.status === 'saving' && 'Saving billing setting…'}
        {state.status === 'saved' &&
          (preference?.use_api
            ? 'Saved. New jobs use API billing.'
            : 'Saved. New jobs use the Codex allowance.')}
      </div>
      {state.status === 'error' && (
        <>
          <p role="alert">{state.message}</p>
          <button type="button" onClick={() => setReload((count) => count + 1)}>
            Reload billing setting
          </button>
        </>
      )}
    </section>
  );
}
