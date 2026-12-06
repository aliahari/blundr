/// <reference types="node" />
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// WCAG AA: text pairs meet 4.5:1 in both themes (redesign/design.md).
const css = readFileSync('src/styles/tokens.css', 'utf8');

function tokens(selector: string): Record<string, string> {
  const body = css.slice(css.indexOf(selector)).match(/\{([^}]*)\}/)![1];
  return Object.fromEntries([...body.matchAll(/(--[\w-]+):\s*(#[0-9a-f]{6})/g)].map(m => [m[1], m[2]]));
}

const channel = (hex: string, i: number) => {
  const c = parseInt(hex.slice(1 + i * 2, 3 + i * 2), 16) / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
};
const luminance = (hex: string) =>
  0.2126 * channel(hex, 0) + 0.7152 * channel(hex, 1) + 0.0722 * channel(hex, 2);
const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

const SURFACES = ['surface', 'surface-container', 'surface-container-high'];
const ON_SURFACES = [
  '--md-sys-color-on-surface', '--md-sys-color-on-surface-variant', '--md-sys-color-primary',
  '--md-sys-color-error', '--md-sys-color-success', '--md-sys-color-warning', '--md-sys-color-info',
  '--ring-openings', '--ring-tactics', '--ring-endgames',
  '--chart-1', '--chart-2', '--chart-3', '--chart-4',
];
const PAIRS = ['primary', 'primary-container', 'secondary-container', 'error-container'];

describe.each([['light', ':root,'], ['dark', ':root[data-theme="dark"]']])('%s tokens', (_, selector) => {
  const t = tokens(selector);

  it('text colours pass AA on every surface', () => {
    const failing = ON_SURFACES.flatMap(fg => SURFACES
      .filter(bg => contrast(t[fg], t[`--md-sys-color-${bg}`]) < 4.5)
      .map(bg => `${fg} on ${bg}`));
    expect(failing).toEqual([]);
  });

  it('on-colours pass AA on their containers', () => {
    const failing = PAIRS.filter(
      role => contrast(t[`--md-sys-color-on-${role}`], t[`--md-sys-color-${role}`]) < 4.5);
    expect(failing).toEqual([]);
  });
});
