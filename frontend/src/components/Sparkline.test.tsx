import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import Sparkline from './Sparkline';

afterEach(cleanup);

describe('Sparkline', () => {
  it('breaks the line at nulls and draws a lone value as a dot', () => {
    const { container } = render(<Sparkline values={[0.2, 0.4, null, 0.5, 0.6, 0.1, null, 0.3]} max={1} />);
    expect(container.querySelectorAll('polyline')).toHaveLength(2);
    expect(container.querySelectorAll('polyline')[1].getAttribute('points')!.split(' ')).toHaveLength(3);
    expect(container.querySelectorAll('circle')).toHaveLength(1);
  });

  it('renders nothing when every value is null', () => {
    const { container } = render(<Sparkline values={[null, null, null]} />);
    expect(container.innerHTML).toBe('');
  });
});
