import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import {
  IconEndgames, IconHome, IconOpenings, IconProgress, IconStrategy, IconTactics, IconTrain,
  IconWoodpecker,
} from './icons';

afterEach(cleanup);

describe('area icons', () => {
  it.each(Object.entries({
    IconHome, IconOpenings, IconTactics, IconEndgames, IconStrategy, IconWoodpecker, IconTrain,
    IconProgress,
  }))('%s is drawn in currentColor at the given size', (_, Icon) => {
    const svg = render(<Icon size={31} />).container.querySelector('svg')!;
    expect([svg.getAttribute('fill'), svg.getAttribute('stroke')]).toContain('currentColor');
    expect(svg.getAttribute('width')).toBe('31');
    expect(svg.getAttribute('height')).toBe('31');
  });
});
