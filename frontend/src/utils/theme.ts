/**
 * Light / dark. The preference ("system" follows the OS) lives in this
 * browser only; `<html data-theme>` is always "light" or "dark" and the
 * tokens in styles/tokens.css switch on it. index.html applies the same rule
 * before the first paint.
 */
export type ThemePref = 'system' | 'light' | 'dark';
export type Theme = 'light' | 'dark';

const KEY = 'blundr.theme';
const QUERY = '(prefers-color-scheme: dark)';
const listeners = new Set<(t: Theme) => void>();

export function getThemePref(): ThemePref {
  try {
    const stored = localStorage.getItem(KEY);
    return stored === 'light' || stored === 'dark' ? stored : 'system';
  } catch {
    return 'system'; // storage blocked
  }
}

// What was chosen this visit, for browsers that block storage
let unsaved: ThemePref | null = null;

export function resolvedTheme(): Theme {
  const pref = unsaved ?? getThemePref();
  if (pref !== 'system') return pref;
  return window.matchMedia?.(QUERY).matches ? 'dark' : 'light';
}

function apply() {
  const theme = resolvedTheme();
  if (document.documentElement.dataset.theme === theme) return;
  document.documentElement.dataset.theme = theme;
  listeners.forEach(cb => cb(theme));
}

export function setThemePref(pref: ThemePref): void {
  try {
    localStorage.setItem(KEY, pref);
    unsaved = null;
  } catch {
    unsaved = pref;
  }
  apply();
}

/** Called whenever the theme on screen changes. Returns an unsubscribe. */
export function onThemeChange(cb: (t: Theme) => void): () => void {
  listeners.add(cb);
  return () => { listeners.delete(cb); };
}

/** Applies the theme and follows the OS while the preference is "system". */
export function initTheme(): () => void {
  apply();
  const media = window.matchMedia?.(QUERY);
  media?.addEventListener('change', apply); // a fixed preference resolves the same
  return () => media?.removeEventListener('change', apply);
}
