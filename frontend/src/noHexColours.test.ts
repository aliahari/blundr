/// <reference types="vite/client" />
import { describe, expect, it } from 'vitest';

// Colours come from tokens (styles/tokens.css) so both themes work. The board
// is the same in both, and its colours live in utils/boardColors.ts.
const COLOUR = /#[0-9a-fA-F]{6}\b|rgba?\(/;
const sources = import.meta.glob<string>(
  ['./**/*.{ts,tsx}', '!./**/*.test.*', '!./utils/boardColors.ts'],
  { query: '?raw', import: 'default', eager: true },
);

describe('no hard-coded colours', () => {
  it('only boardColors.ts names a colour', () => {
    expect(Object.keys(sources).length).toBeGreaterThan(20);
    const offenders = Object.entries(sources).flatMap(([file, text]) => text.split('\n')
      .map((line, i) => (COLOUR.test(line) ? `${file}:${i + 1} ${line.trim()}` : ''))
      .filter(Boolean));
    expect(offenders).toEqual([]);
  });
});
