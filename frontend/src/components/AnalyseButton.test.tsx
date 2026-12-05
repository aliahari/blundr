import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import AnalyseButton from './AnalyseButton';

vi.mock('react-chessboard', () => ({ Chessboard: () => null }));
vi.mock('../utils/engine', async () => {
  const actual = await vi.importActual<typeof import('../utils/engine')>('../utils/engine');
  return {
    ...actual, analyse: vi.fn(), stopAnalysis: vi.fn(), engineAvailable: vi.fn().mockResolvedValue(true),
  };
});

afterEach(cleanup);

describe('AnalyseButton', () => {
  it('opens the analysis board and closes it again', () => {
    render(<AnalyseButton fen="8/8/8/8/8/8/k7/K7 w - - 0 1" orientation="white" />);
    expect(screen.queryByRole('dialog')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Analyse' }));
    expect(screen.getByRole('dialog', { name: 'Analysis board' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Close analysis' }));
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
