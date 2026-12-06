import { act, cleanup, render, screen } from '@testing-library/react';
import { createElement } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setThemePref } from './theme';
import { useThemeColors } from './themeColors';

function Probe() {
  const { primary } = useThemeColors({ primary: '--md-sys-color-primary' });
  return createElement('span', null, primary);
}

describe('useThemeColors', () => {
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('re-renders on theme change', () => {
    const store = new Map<string, string>();
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => { store.set(k, v); },
    });
    const style = document.createElement('style');
    style.textContent = ':root[data-theme="light"] { --md-sys-color-primary: green; }'
      + ':root[data-theme="dark"] { --md-sys-color-primary: mint; }';
    document.head.appendChild(style);
    setThemePref('light');
    render(createElement(Probe));
    expect(screen.getByText('green')).toBeTruthy();
    act(() => setThemePref('dark'));
    expect(screen.getByText('mint')).toBeTruthy();
    style.remove();
  });
});
