import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getThemePref, initTheme, onThemeChange, resolvedTheme, setThemePref } from './theme';

// A prefers-color-scheme media query the test can flip.
function mockMedia(dark: boolean) {
  const listeners = new Set<() => void>();
  const media = {
    matches: dark,
    addEventListener: (_: string, cb: () => void) => listeners.add(cb),
    removeEventListener: (_: string, cb: () => void) => listeners.delete(cb),
  };
  vi.stubGlobal('matchMedia', () => media);
  return (next: boolean) => {
    media.matches = next;
    listeners.forEach(cb => cb());
  };
}

describe('theme', () => {
  let stop: (() => void) | undefined;

  beforeEach(() => {
    // Node 25+ has its own, empty `localStorage` global that hides jsdom's
    const store = new Map<string, string>();
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v); },
    });
    delete document.documentElement.dataset.theme;
  });
  afterEach(() => {
    stop?.();
    stop = undefined;
    vi.unstubAllGlobals();
  });

  it('default is system and follows the media query', () => {
    mockMedia(true);
    stop = initTheme();
    expect(getThemePref()).toBe('system');
    expect(resolvedTheme()).toBe('dark');
    expect(document.documentElement.dataset.theme).toBe('dark');
  });

  it("setThemePref('light') stores and applies", () => {
    mockMedia(true);
    stop = initTheme();
    setThemePref('light');
    expect(localStorage.getItem('blundr.theme')).toBe('light');
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('system pref follows an OS change', () => {
    const flip = mockMedia(false);
    stop = initTheme();
    const seen = vi.fn();
    const off = onThemeChange(seen);
    flip(true);
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(seen).toHaveBeenCalledTimes(1);
    expect(seen).toHaveBeenCalledWith('dark');
    off();
  });

  it('a fixed pref ignores OS changes', () => {
    const flip = mockMedia(false);
    stop = initTheme();
    setThemePref('light');
    flip(true);
    expect(document.documentElement.dataset.theme).toBe('light');
  });

  it('an unknown stored value reads as system', () => {
    mockMedia(false);
    localStorage.setItem('blundr.theme', 'sepia');
    expect(getThemePref()).toBe('system');
  });
});
