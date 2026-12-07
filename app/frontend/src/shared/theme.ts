export type ThemePreference = 'system' | 'light' | 'dark';

const storageKey = 'research-workspace-theme';
const changeEvent = 'workspace-theme-change';

function isPreference(value: unknown): value is ThemePreference {
  return value === 'light' || value === 'dark' || value === 'system';
}

function savedPreference(): ThemePreference {
  try {
    const saved = localStorage.getItem(storageKey);
    return isPreference(saved) ? saved : 'system';
  } catch {
    return 'system';
  }
}

export function currentThemePreference(): ThemePreference {
  const preference = document.documentElement.dataset.themePreference;
  return isPreference(preference) ? preference : 'system';
}

function applyTheme(preference: ThemePreference) {
  const dark =
    preference === 'dark' ||
    (preference === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.dataset.themePreference = preference;
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  window.dispatchEvent(new Event(changeEvent));
}

export function setThemePreference(preference: ThemePreference) {
  try {
    localStorage.setItem(storageKey, preference);
  } catch {
    // The current page remains configurable when browser storage is unavailable.
  }
  applyTheme(preference);
}

export function observeTheme(listener: () => void) {
  window.addEventListener(changeEvent, listener);
  return () => window.removeEventListener(changeEvent, listener);
}

// Runs from a small blocking external script before the first stylesheet is painted.
export function initializeTheme() {
  applyTheme(savedPreference());
  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => {
    if (currentThemePreference() === 'system') applyTheme('system');
  });
  window.addEventListener('storage', (event) => {
    if (event.key === storageKey || event.key === null) applyTheme(savedPreference());
  });
}
