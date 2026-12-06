import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import OpeningPicker from './OpeningPicker';

const board = vi.fn();
vi.mock('react-chessboard', () => ({ Chessboard: (props: object) => { board(props); return null; } }));
const FEN = 'rnbqkbnr/pppp1ppp/8/4p3/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq - 1 2';
vi.mock('../../services/api', () => ({
  getSuggestedOpenings: vi.fn().mockResolvedValue([]),
  getCourses: vi.fn().mockResolvedValue([{
    id: 1, color: 'black', name: 'Vienna Game', eco: 'C25', depth: 6, done: 1, total: 4,
    finished: false, complete: true, drill: null, due: 2, entry_fen: 'rnbqkbnr/pppp1ppp/8/4p3/4P3/2N5/PPPP1PPP/R1BQKBNR b KQkq - 1 2',
  }]),
  searchOpenings: vi.fn(), startCourse: vi.fn(), deleteCourse: vi.fn(), conflictsOf: vi.fn(),
}));

afterEach(cleanup);

it("shows a course as a card with its opening's board and the knight", async () => {
  const { container } = render(<OpeningPicker color="black" onStart={() => {}} />);
  await screen.findByText(/Vienna Game/);
  expect(board).toHaveBeenLastCalledWith(expect.objectContaining({
    position: FEN, boardOrientation: 'black', boardWidth: 96, arePiecesDraggable: false,
  }));
  expect(container.querySelector('.course-card svg[aria-hidden="true"]')).not.toBeNull();
});
