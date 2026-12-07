import { useEffect, useRef, useState } from 'react';
import { AgentExecutionSettings } from './AgentExecutionSettings';
import { currentThemePreference, observeTheme, setThemePreference } from './theme';
import type { ThemePreference } from './theme';

export function WorkspaceSettings() {
  const dialog = useRef<HTMLDialogElement>(null);
  const [open, setOpen] = useState(false);
  const pendingBillingSave = useRef<Promise<unknown> | null>(null);
  const [preference, setPreference] = useState(currentThemePreference);
  useEffect(() => observeTheme(() => setPreference(currentThemePreference())), []);

  return (
    <>
      <button
        className="workspace-settings-button"
        aria-label="Workspace settings"
        onClick={() => {
          dialog.current?.showModal();
          setOpen(true);
        }}
      >
        <svg
          width="20"
          height="20"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.7"
          strokeLinecap="round"
          aria-hidden="true"
        >
          <path d="M4 7h16M4 17h16" />
          <circle cx="9" cy="7" r="3" />
          <circle cx="15" cy="17" r="3" />
        </svg>
        <span>Settings</span>
      </button>
      <dialog
        ref={dialog}
        className="workspace-settings"
        aria-labelledby="workspace-settings-title"
        onClose={() => setOpen(false)}
      >
        <div className="workspace-settings-heading">
          <h2 id="workspace-settings-title">Workspace settings</h2>
          <button type="button" aria-label="Close settings" onClick={() => dialog.current?.close()}>
            ×
          </button>
        </div>
        <label htmlFor="workspace-appearance">Appearance</label>
        <select
          id="workspace-appearance"
          value={preference}
          onChange={(event) => setThemePreference(event.target.value as ThemePreference)}
          aria-describedby="workspace-appearance-description"
        >
          <option value="system">System</option>
          <option value="light">Light</option>
          <option value="dark">Dark</option>
        </select>
        <p id="workspace-appearance-description">
          System follows your device’s appearance. Your choice is saved in this browser for all
          workspace sections.
        </p>
        {open && <AgentExecutionSettings pendingSave={pendingBillingSave} />}
      </dialog>
    </>
  );
}
