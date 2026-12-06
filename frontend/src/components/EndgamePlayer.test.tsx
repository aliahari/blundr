import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { EndgamePractice, EndgameReveal } from '../types';
import * as api from '../services/api';
import { ApiError } from '../services/api';
import EndgamePlayer from './EndgamePlayer';

// The board's props of the last render, to play moves through its drop handler
let board: any = null;
vi.mock('react-chessboard', () => ({
  Chessboard: (props: any) => { board = props; return null; },
}));
vi.mock('../services/api', async () => {
  const actual = await vi.importActual<typeof import('../services/api')>('../services/api');
  return {
    ApiError: actual.ApiError,
    answerCard: vi.fn(),
    postTrainingRun: vi.fn(),
    postEndgameMove: vi.fn(),
    getEndgameReveal: vi.fn(),
  };
});

afterEach(cleanup);

// White: Ke1, Ra1; black: Ke8. White to move.
const ROOK = '4k3/8/8/8/8/8/8/R3K3 w - - 0 1';
// White: Ke1, pawn e7; black: Ka2. White to move.
const PAWN = '8/4P3/8/8/8/8/k7/4K3 w - - 0 1';

const practice = (over: Partial<EndgamePractice> = {}): EndgamePractice => ({
  card_id: 7, endgame_id: 3, fen_start: ROOK, target: 'win', player_color: 'white',
  played_at: '2026-11-12T10:00:00', opponent: 'alice', due_count: 2, ...over,
});

const REVEAL: EndgameReveal = {
  ending_type: 'rook', ending_label: 'Rook',
  explanation: { what_went_wrong: 'The rook left the back rank.', the_idea: 'Cut the king off.' },
  played_san: 'Ra2', best_san: 'Ra7', line_san: ['Ra7'],
};

const FAILED = { status: 'failed' as const, reply_uci: null, slipped: { ply: 1, played_uci: 'a1a2', better_uci: 'a1a7' } };

beforeEach(() => {
  board = null;
  vi.mocked(api.answerCard).mockReset().mockResolvedValue({} as any);
  vi.mocked(api.postTrainingRun).mockReset();
  vi.mocked(api.postEndgameMove).mockReset();
  vi.mocked(api.getEndgameReveal).mockReset().mockResolvedValue(REVEAL);
});

/** Plays a move by dropping it on the board. */
function drop(from: string, to: string, piece = 'wR') {
  let played = false;
  act(() => { played = board.onPieceDrop(from, to, piece); });
  return played;
}

describe('EndgamePlayer', () => {
  it('offers Analyse only once the run is over, at the start position', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue(FAILED);
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);
    expect(screen.queryByRole('button', { name: 'Analyse' })).toBeNull();
    drop('a1', 'a2');
    expect(await screen.findByText('Slipped')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Analyse' })).toBeTruthy();
  });

  it('says what to do: win this or hold the draw', () => {
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);
    expect(screen.getByText('Win this')).toBeTruthy();
    cleanup();
    render(<EndgamePlayer practice={practice({ target: 'draw' })} onNext={() => {}} />);
    expect(screen.getByText('Hold the draw')).toBeTruthy();
  });

  it('grades the first run once, then replays without grading or explanation', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue(FAILED);
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);

    drop('a1', 'a2');
    expect(await screen.findByText('Slipped')).toBeTruthy();
    expect(api.postEndgameMove).toHaveBeenCalledWith(3, ['a1a2']);
    expect(api.answerCard).toHaveBeenCalledTimes(1);
    expect(api.answerCard).toHaveBeenCalledWith(7, false);
    expect(api.postTrainingRun).toHaveBeenCalledTimes(1);
    expect(api.postTrainingRun).toHaveBeenCalledWith('endgames', 'endgame:3');
    expect(await screen.findByText('The rook left the back rank.')).toBeTruthy();
    expect(screen.getByText('Cut the king off.')).toBeTruthy();
    expect(screen.getByText('Rook')).toBeTruthy();
    // The slip position: played move red, better move green
    expect(board.position).toBe(ROOK);
    expect(board.customSquareStyles.a2).toBeTruthy();
    expect(board.customSquareStyles.a7).toBeTruthy();
    expect(board.customSquareStyles.a2).not.toEqual(board.customSquareStyles.a7);

    act(() => screen.getByRole('button', { name: 'Play again' }).click());
    expect(board.position).toBe(ROOK);
    expect(screen.queryByText('Slipped')).toBeNull();
    drop('a1', 'a2');
    expect(await screen.findByText('Slipped')).toBeTruthy();
    expect(api.postEndgameMove).toHaveBeenCalledTimes(2);
    expect(api.answerCard).toHaveBeenCalledTimes(1);
    expect(api.postTrainingRun).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('The rook left the back rank.')).toBeNull();
    expect(screen.queryByText('Cut the king off.')).toBeNull();
  });

  it('plays the reply, then grades a secured run as right', async () => {
    vi.mocked(api.postEndgameMove)
      .mockResolvedValueOnce({ status: 'playing', reply_uci: 'e8d8', slipped: null })
      .mockResolvedValueOnce({ status: 'secured', reply_uci: null, slipped: null });
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);

    drop('a1', 'a7');
    await waitFor(() => expect(board.position).toBe('3k4/R7/8/8/8/8/8/4K3 w - - 2 2'));
    drop('e1', 'e2', 'wK');
    expect(await screen.findByText('Converted')).toBeTruthy();
    expect(api.postEndgameMove).toHaveBeenLastCalledWith(3, ['a1a7', 'e8d8', 'e1e2']);
    expect(api.answerCard).toHaveBeenCalledWith(7, true);
  });

  it('locks the board while a move is being judged', async () => {
    let resolve: (v: any) => void = () => {};
    vi.mocked(api.postEndgameMove).mockReturnValue(new Promise((r) => { resolve = r; }));
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);

    drop('a1', 'a7');
    expect(board.arePiecesDraggable).toBe(false);
    expect(drop('e1', 'e2', 'wK')).toBe(false);
    expect(api.postEndgameMove).toHaveBeenCalledTimes(1);
    await act(async () => resolve({ status: 'playing', reply_uci: 'e8d8', slipped: null }));
    expect(board.arePiecesDraggable).toBe(true);
  });

  it('says the engine is busy and lets the move be sent again', async () => {
    vi.mocked(api.postEndgameMove)
      .mockRejectedValueOnce(new ApiError('engine busy', 'unknown_error', 503))
      .mockResolvedValueOnce({ status: 'playing', reply_uci: 'e8d8', slipped: null });
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);

    drop('a1', 'a7');
    expect(await screen.findByText('Engine busy — try again')).toBeTruthy();
    expect(board.position).toBe(ROOK);
    expect(board.arePiecesDraggable).toBe(true);

    drop('a1', 'a7');
    await waitFor(() => expect(board.position).toBe('3k4/R7/8/8/8/8/8/4K3 w - - 2 2'));
    expect(api.postEndgameMove).toHaveBeenCalledTimes(2);
    expect(api.postEndgameMove).toHaveBeenLastCalledWith(3, ['a1a7']);
    expect(screen.queryByText('Engine busy — try again')).toBeNull();
  });

  it('sends a promotion with its piece', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue({ status: 'playing', reply_uci: 'a2b2', slipped: null });
    render(<EndgamePlayer practice={practice({ fen_start: PAWN })} onNext={() => {}} />);

    drop('e7', 'e8', 'wQ');
    await waitFor(() => expect(api.postEndgameMove).toHaveBeenCalledWith(3, ['e7e8q']));
  });

  it('still shows the result when the grade fails to save, and replays post nothing', async () => {
    vi.mocked(api.answerCard).mockRejectedValue(new Error('offline'));
    vi.mocked(api.postEndgameMove).mockResolvedValue(FAILED);
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);

    drop('a1', 'a2');
    expect(await screen.findByText('Slipped')).toBeTruthy();
    await screen.findByText(/Couldn't save that result/);
    act(() => screen.getByRole('button', { name: 'Play again' }).click());
    drop('a1', 'a2');
    await waitFor(() => expect(api.postEndgameMove).toHaveBeenCalledTimes(2));
    expect(await screen.findByText('Slipped')).toBeTruthy();
    expect(api.answerCard).toHaveBeenCalledTimes(1);
    expect(api.postTrainingRun).toHaveBeenCalledTimes(1);
  });

  it('shows the reply that ended the run before the result', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue({
      status: 'secured', reply_uci: 'e8d8', slipped: null,
    });
    render(<EndgamePlayer practice={practice({ target: 'draw' })} onNext={() => {}} />);

    drop('a1', 'a7');
    expect(await screen.findByText('Held')).toBeTruthy();
    expect(board.position).toBe('3k4/R7/8/8/8/8/8/4K3 w - - 2 2');
  });

  it('waits for the grade to be saved before Next moves on', async () => {
    let resolveGrade: (v: any) => void = () => {};
    vi.mocked(api.answerCard).mockReturnValue(new Promise((r) => { resolveGrade = r; }));
    vi.mocked(api.postEndgameMove).mockResolvedValue(FAILED);
    const onNext = vi.fn();
    render(<EndgamePlayer practice={practice()} onNext={onNext} />);
    drop('a1', 'a2');
    await screen.findByText('Slipped');
    await act(async () => screen.getByRole('button', { name: /Next/ }).click());
    expect(onNext).not.toHaveBeenCalled();
    await act(async () => resolveGrade({}));
    expect(onNext).toHaveBeenCalledTimes(1);
  });

  it('moves on from Next even when the grade failed to save', async () => {
    vi.mocked(api.answerCard).mockRejectedValue(new Error('offline'));
    vi.mocked(api.postEndgameMove).mockResolvedValue(FAILED);
    const onNext = vi.fn();
    render(<EndgamePlayer practice={practice()} onNext={onNext} />);
    drop('a1', 'a2');
    await screen.findByText(/Couldn't save that result/);
    await act(async () => screen.getByRole('button', { name: /Next/ }).click());
    expect(onNext).toHaveBeenCalledTimes(1);
  });

  it('shows a slip without a better move when none came back', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue({
      ...FAILED, slipped: { ...FAILED.slipped, better_uci: null },
    });
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);
    drop('a1', 'a2');
    expect(await screen.findByText('Slipped')).toBeTruthy();
    expect(board.customSquareStyles.a2).toBeTruthy();
    expect(board.customSquareStyles.a7).toBeUndefined();
    expect(board.customArrows).toHaveLength(1);
    expect(screen.queryByText(/better was/)).toBeNull();
    expect(screen.getByText(/You played/)).toBeTruthy();
  });

  it('blames no move when a run fails without a slip', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue({ status: 'failed', reply_uci: null, slipped: null });
    render(<EndgamePlayer practice={practice()} onNext={() => {}} />);
    drop('a1', 'a2');
    expect(await screen.findByText('Not kept winning')).toBeTruthy();
    expect(screen.getByText(/No single move lost it/)).toBeTruthy();
    expect(screen.queryByText('Slipped')).toBeNull();
    expect(screen.queryByText(/You played/)).toBeNull();
    expect(board.customArrows).toHaveLength(0);
    expect(vi.mocked(api.answerCard)).toHaveBeenCalledWith(7, false);
  });

  it('says a hold run was not held when no move is to blame', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue({ status: 'failed', reply_uci: null, slipped: null });
    render(<EndgamePlayer practice={practice({ target: 'draw' })} onNext={() => {}} />);
    drop('a1', 'a2');
    expect(await screen.findByText('Not held')).toBeTruthy();
  });

  it('calls onNext from Next', async () => {
    vi.mocked(api.postEndgameMove).mockResolvedValue(FAILED);
    const onNext = vi.fn();
    render(<EndgamePlayer practice={practice()} onNext={onNext} />);
    drop('a1', 'a2');
    await screen.findByText('Slipped');
    await act(async () => screen.getByRole('button', { name: /Next/ }).click());
    expect(onNext).toHaveBeenCalledTimes(1);
  });
});
