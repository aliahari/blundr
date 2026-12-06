import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import Knight, { KnightPose } from './Knight';

afterEach(cleanup);

const POSES: KnightPose[] = ['waving', 'thinking', 'pointing', 'celebrating', 'asleep'];

describe.each(POSES)('Knight %s', (pose) => {
  it('is one decorative svg, 120 wide by default', () => {
    const { container } = render(<Knight pose={pose} />);
    const svgs = container.querySelectorAll('svg');
    expect(svgs).toHaveLength(1);
    expect(svgs[0].getAttribute('aria-hidden')).toBe('true');
    expect(svgs[0].getAttribute('width')).toBe('120');
  });

  it('takes a size', () => {
    const { container } = render(<Knight pose={pose} size={40} />);
    expect(container.querySelector('svg')!.getAttribute('width')).toBe('40');
  });
});

it('draws each pose differently', () => {
  const drawings = POSES.map((p) => render(<Knight pose={p} />).container.innerHTML);
  expect(new Set(drawings).size).toBe(POSES.length);
});
