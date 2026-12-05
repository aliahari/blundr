"""
Engine analysis: replay games with python-chess, evaluate every position
with Stockfish, and flag the user's moves that sharply dropped their win
probability.

Runs as a background asyncio task per user; progress is reported through an
in-memory AnalysisJob that the status endpoint reads. Blunders are persisted
as each game finishes, so a crash mid-job keeps completed work; they feed the
blunder-rate chart but no longer get review cards: training comes from the
game's tactics (tactics_service.process_game, run right after, Phase 3 D5).
"""
import asyncio
import json
import logging
import math
from dataclasses import dataclass, field

import chess
import chess.engine
from sqlalchemy import select

from ..config import settings
from ..db import async_session
from ..models.db_models import AnalyzedGame, Blunder
from ..models.game import LichessGame
from .tactics_service import process_game

logger = logging.getLogger(__name__)

STANDARD_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
MATE_SCORE = 10000

# One search thread per engine — parallelism comes from running several
# engine processes side by side (see ANALYSIS_CONCURRENCY)
ENGINE_OPTIONS = {"Threads": 1, "Hash": 64}


def _analysis_limit() -> chess.engine.Limit:
    """Depth-limited search with a wall-clock safety cap."""
    return chess.engine.Limit(
        depth=settings.ANALYSIS_DEPTH,
        time=settings.ANALYSIS_MAX_TIME_PER_POSITION,
    )


async def _open_engine() -> chess.engine.Protocol:
    """Start a configured Stockfish process."""
    transport, engine = await chess.engine.popen_uci(settings.STOCKFISH_PATH)
    await engine.configure(ENGINE_OPTIONS)
    return engine


async def _quit_engine(engine: chess.engine.Protocol) -> None:
    """Shut an engine down; one that already died is just dropped."""
    try:
        await asyncio.wait_for(engine.quit(), 5)
    except Exception:
        logger.debug("Engine quit failed (already gone?)", exc_info=True)


async def _reopen_engine(engine: chess.engine.Protocol) -> chess.engine.Protocol:
    """Replace an engine that died or errored with a fresh process."""
    await _quit_engine(engine)
    return await _open_engine()


def win_prob(cp: int) -> float:
    """
    Convert a centipawn eval to a win probability in [0, 100].

    Same sigmoid Lichess uses for its accuracy metrics — it saturates for
    large evals, so a drop from +9 to +5 (both ~100%) isn't a "blunder"
    while a drop from +1 to -1 is.
    """
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


@dataclass
class AnalysisJob:
    """In-memory progress snapshot for one user's analysis run."""
    state: str = "running"  # running | done | error
    games_total: int = 0
    games_done: int = 0
    blunders_found: int = 0
    error: str | None = None
    # Move backfill for games analyzed before Phase 1 (backfill_service),
    # run at the tail of the same sync task.
    backfill_total: int = 0
    backfill_done: int = 0
    task: asyncio.Task | None = field(default=None, repr=False)


@dataclass
class PvPly:
    """One ply of a principal variation (post-blunder, or post-best-move)."""
    move_uci: str
    move_san: str
    eval_cp: int  # user_color's POV, position after this ply


@dataclass
class DetectedBlunder:
    """One flagged move, ready to persist."""
    ply: int
    fen_before: str
    move_played_uci: str
    move_played_san: str
    best_move_uci: str
    best_move_san: str
    eval_before_cp: int
    eval_after_cp: int
    win_prob_before: float
    win_prob_drop: float
    refutation_uci: str | None = None  # engine's punish of the played move
    refutation_san: str | None = None
    # Up to REFUTATION_LINE_PLIES plies continuing from refutation_uci, for
    # the avoid card's first-exposure teaching animation. Empty when there's
    # no refutation (game ended on the blunder move itself).
    refutation_line: list[PvPly] = field(default_factory=list)
    # The mirror image: up to REFUTATION_LINE_PLIES plies of what best play
    # looks like instead, starting with the opponent's reply to best_move.
    # Answers "why was that the best move?" once the card is solved — the
    # refutation line can't, since it follows the move that wasn't played.
    best_line: list[PvPly] = field(default_factory=list)


def _dump_line(plies: list[PvPly]) -> str | None:
    """Serialize a PV line for its TEXT column; None rather than '[]' when empty."""
    if not plies:
        return None
    return json.dumps([
        {"move_uci": p.move_uci, "move_san": p.move_san, "eval_cp": p.eval_cp}
        for p in plies
    ])


def _terminal_cp(board: chess.Board, user_color: chess.Color) -> int:
    """Score a game-over board from user_color's POV (mate/stalemate)."""
    if board.is_checkmate():
        # The side that just moved delivered mate
        return -MATE_SCORE if board.turn == user_color else MATE_SCORE
    return 0  # stalemate / insufficient material / 75-move etc.


async def _build_pv_line(
    engine: chess.engine.Protocol,
    limit: chess.engine.Limit,
    from_fen: str,
    pv: list[chess.Move],
    user_color: chess.Color,
) -> list[PvPly]:
    """
    Walk up to REFUTATION_LINE_PLIES moves of pv (already known — free, it's
    the same PV already fetched from the engine) starting at from_fen,
    fetching the eval at each resulting position (the part that costs an
    extra analyse() call per ply). Stops early if a line move ends the game
    before REFUTATION_LINE_PLIES is reached.

    Used for both directions of a blunder: the punishing line that follows
    the move played, and the line that follows the move that should have
    been played.
    """
    line_board = chess.Board(from_fen)
    line: list[PvPly] = []
    for mv in pv[: settings.REFUTATION_LINE_PLIES]:
        san = line_board.san(mv)
        line_board.push(mv)
        if line_board.is_game_over():
            line.append(PvPly(mv.uci(), san, _terminal_cp(line_board, user_color)))
            break
        line_info = await engine.analyse(line_board, limit)
        cp = line_info["score"].pov(user_color).score(mate_score=MATE_SCORE)
        line.append(PvPly(mv.uci(), san, cp))
    return line


@dataclass
class GameAnalysis:
    """Everything one pass over a game produces."""
    blunders: list[DetectedBlunder]
    # One entry per replayed ply: {san, uci, eval_cp, best_uci}. eval_cp is
    # the eval after the move (user_color's POV); best_uci is the engine's
    # best move in the position before it (None if the engine gave no PV).
    positions: list[dict]
    initial_eval_cp: int  # eval of the starting position, user_color's POV
    user_moves: int  # how many of the replayed plies were the user's


async def detect_blunders(
    engine: chess.engine.Protocol,
    game: LichessGame,
    user_color: chess.Color,
) -> list[DetectedBlunder]:
    """The user's blunders in a game (see analyze_game for the full result)."""
    return (await analyze_game(engine, game, user_color)).blunders


async def analyze_game(
    engine: chess.engine.Protocol,
    game: LichessGame,
    user_color: chess.Color,
) -> GameAnalysis:
    """
    Evaluate every position of a game: the user's blunders, plus the move
    data (eval after each move, engine's best move before it) the analysis
    computes anyway.

    One engine.analyse call per position gives both the eval and (via the
    principal variation) the best move for positions where the user is to
    move — no second pass needed, and keeping the move data costs no extra
    engine calls.
    """
    limit = _analysis_limit()
    board = chess.Board()

    blunders: list[DetectedBlunder] = []
    positions: list[dict] = []
    user_moves = 0

    # Eval + principal variation of the current position, carried into the
    # next iteration. The PV's head is the best move; the rest is what best
    # play would have looked like, needed only when a blunder is flagged.
    info = await engine.analyse(board, limit)
    prev_cp = info["score"].pov(user_color).score(mate_score=MATE_SCORE)
    prev_pv = list(info.get("pv") or [])
    prev_best = prev_pv[0] if prev_pv else None
    initial_eval_cp = prev_cp

    for ply, san in enumerate(game.moves, start=1):
        fen_before = board.fen()
        user_to_move = board.turn == user_color

        try:
            move = board.push_san(san)
        except ValueError:
            # Corrupt/variant move list — stop analyzing this game
            logger.warning(f"Game {game.id}: cannot replay move {ply} ({san!r}), stopping")
            break

        game_over = board.is_game_over()
        if game_over:
            # Terminal positions can't be sent to the engine; score them
            # directly. A stalemate from a winning position is a classic
            # blunder, so don't just skip these.
            cp = _terminal_cp(board, user_color)
        else:
            info = await engine.analyse(board, limit)
            cp = info["score"].pov(user_color).score(mate_score=MATE_SCORE)

        positions.append({
            "san": san,
            "uci": move.uci(),
            "eval_cp": cp,
            "best_uci": prev_best.uci() if prev_best is not None else None,
        })
        if user_to_move:
            user_moves += 1

        if user_to_move and prev_best is not None and move != prev_best:
            prev_win = win_prob(prev_cp)
            drop = prev_win - win_prob(cp)
            # Both gates must hold: a sharp drop (drop threshold) that also
            # cost a position the player still had real chances in (min
            # win% threshold) — a drop from 4% to 0% isn't worth drilling.
            if (
                drop >= settings.BLUNDER_WINPROB_THRESHOLD
                and prev_win >= settings.BLUNDER_MIN_WINPROB_BEFORE
            ):
                # Recompute SAN of the best move against the pre-move board
                pre_board = chess.Board(fen_before)
                # The opponent's punish: engine's best reply to the played
                # move (pv head of the position we just evaluated). Empty on
                # terminal positions (no reply exists).
                pv = [] if game_over else (info.get("pv") or [])
                refutation = pv[0] if pv else None
                # refutation_line[0] duplicates refutation's move by design,
                # but carries a different eval: eval_after_cp is the root
                # post-blunder eval (before the opponent replies), while
                # refutation_line[0].eval_cp is the eval after it.
                refutation_line = (
                    await _build_pv_line(engine, limit, board.fen(), pv, user_color)
                    if pv else []
                )
                # And the other direction: what best play looks like. prev_pv
                # came from the pre-move position, so its head IS best_move —
                # push that, then walk the rest, leaving a line that starts
                # with the opponent's reply to it. Short PV (a best move that
                # ends the game) means there's nothing to walk.
                best_board = chess.Board(fen_before)
                best_board.push(prev_best)
                best_line = (
                    await _build_pv_line(
                        engine, limit, best_board.fen(), prev_pv[1:], user_color
                    )
                    if len(prev_pv) > 1 else []
                )
                blunders.append(DetectedBlunder(
                    ply=ply,
                    fen_before=fen_before,
                    move_played_uci=move.uci(),
                    move_played_san=san,
                    best_move_uci=prev_best.uci(),
                    best_move_san=pre_board.san(prev_best),
                    eval_before_cp=prev_cp,
                    eval_after_cp=cp,
                    win_prob_before=round(prev_win, 1),
                    win_prob_drop=round(drop, 1),
                    refutation_uci=refutation.uci() if refutation else None,
                    refutation_san=board.san(refutation) if refutation else None,
                    refutation_line=refutation_line,
                    best_line=best_line,
                ))

        if game_over:
            break

        prev_cp = cp
        prev_pv = list(info.get("pv") or [])
        prev_best = prev_pv[0] if prev_pv else None

    return GameAnalysis(
        blunders=blunders,
        positions=positions,
        initial_eval_cp=initial_eval_cp,
        user_moves=user_moves,
    )


async def _check_against_repertoire(user_id: int, game_id: int) -> None:
    """Check a newly saved game against the user's repertoire (Phase 2, D6)."""
    # Imported here: deviation_service -> repertoire_service imports this module.
    from .deviation_service import check_games
    try:
        async with async_session() as db:
            await check_games(db, user_id, [game_id])
            await db.commit()
    except Exception:
        # The game and its blunders are saved; the check runs again for any
        # game left unchecked the next time the repertoire changes.
        logger.exception(f"Repertoire check failed for game {game_id}, continuing")


async def _find_tactics(engine: chess.engine.Protocol, game_id: int) -> bool:
    """Find a newly saved game's tactics with the worker's engine (Phase 3, D5).
    Returns False when the engine failed, so the caller replaces it."""
    # On any failure the game and its blunders are saved and tactics_version
    # stays NULL, so the tactics backfill picks the game up after a sync.
    try:
        async with async_session() as db:
            game = await db.get(AnalyzedGame, game_id)
            if game is not None:
                await process_game(db, engine, game)
                await db.commit()
    except chess.engine.EngineError:
        logger.exception(f"Engine failed in the tactics check of game {game_id}; restarting it")
        return False
    except Exception:
        logger.exception(f"Tactics check failed for game {game_id}, continuing")
    return True


async def run_analysis_job(
    job: AnalysisJob,
    user_id: int,
    lichess_username: str,
    games: list[LichessGame],
) -> None:
    """
    Analyze a batch of games for a user, persisting results per game.

    Games are spread over ANALYSIS_CONCURRENCY parallel engine workers,
    each with its own Stockfish process. Games already analyzed for this
    user were filtered out before the job started; games where the user
    didn't play are skipped.
    """
    lichess_id = lichess_username.lower()
    queue: asyncio.Queue = asyncio.Queue()
    for game in games:
        queue.put_nowait(game)

    async def analyze_one(engine: chess.engine.Protocol, game: LichessGame) -> bool:
        """Analyze and save one game; False when the engine must be replaced."""
        if game.initial_fen != STANDARD_FEN:
            logger.info(f"Skipping non-standard game {game.id}")
            return True

        if game.white.id.lower() == lichess_id:
            user_color = chess.WHITE
        elif game.black.id.lower() == lichess_id:
            user_color = chess.BLACK
        else:
            logger.info(f"Skipping game {game.id}: user not a player")
            return True

        analysis = await analyze_game(engine, game, user_color)
        found = analysis.blunders

        async with async_session() as db:
            analyzed = AnalyzedGame(
                user_id=user_id,
                lichess_game_id=game.id,
                lichess_username=lichess_username,
                user_color="white" if user_color == chess.WHITE else "black",
                white_name=game.white.name,
                black_name=game.black.name,
                result=game.result,
                played_at=game.created_at.replace(tzinfo=None),
                positions=json.dumps(analysis.positions),
                user_moves=analysis.user_moves,
                speed=game.speed or None,
                initial_eval_cp=analysis.initial_eval_cp,
                termination=game.end_status,
            )
            db.add(analyzed)
            await db.flush()

            for b in found:
                blunder = Blunder(
                    user_id=user_id,
                    game_id=analyzed.id,
                    ply=b.ply,
                    fen_before=b.fen_before,
                    move_played_uci=b.move_played_uci,
                    move_played_san=b.move_played_san,
                    best_move_uci=b.best_move_uci,
                    best_move_san=b.best_move_san,
                    refutation_uci=b.refutation_uci,
                    refutation_san=b.refutation_san,
                    refutation_line=_dump_line(b.refutation_line),
                    best_line=_dump_line(b.best_line),
                    eval_before_cp=b.eval_before_cp,
                    eval_after_cp=b.eval_after_cp,
                    win_prob_drop=b.win_prob_drop,
                )
                # No review cards: the game's tactics are trained instead (below).
                db.add(blunder)

            await db.commit()
            analyzed_id = analyzed.id

        job.blunders_found += len(found)
        engine_ok = await _find_tactics(engine, analyzed_id)
        await _check_against_repertoire(user_id, analyzed_id)
        return engine_ok

    async def worker() -> None:
        engine = await _open_engine()
        try:
            while True:
                try:
                    game = queue.get_nowait()
                except asyncio.QueueEmpty:
                    return
                try:
                    engine_ok = await analyze_one(engine, game)
                except Exception:
                    logger.exception(f"Failed to analyze game {game.id}, continuing")
                    engine_ok = True
                finally:
                    job.games_done += 1
                if not engine_ok:
                    engine = await _reopen_engine(engine)
        finally:
            await _quit_engine(engine)

    try:
        n_workers = max(1, min(settings.ANALYSIS_CONCURRENCY, len(games)))
        await asyncio.gather(*(worker() for _ in range(n_workers)))
        job.state = "done"
        logger.info(
            f"Analysis done for user {user_id}: {job.games_done} games, "
            f"{job.blunders_found} blunders ({n_workers} workers)"
        )
    except Exception as e:
        logger.exception(f"Analysis job failed for user {user_id}")
        job.state = "error"
        job.error = str(e)


async def best_reply_to_move(fen: str, move_uci: str) -> dict:
    """
    Evaluate a move the user is considering: push it and ask the engine for
    the opponent's best reply. Used by the review UI to show why a wrong
    attempt fails.

    Returns a dict with the attempted move's SAN, the reply (None if the
    move ends the game), and the resulting eval from the mover's perspective.

    Raises:
        ValueError: On an invalid FEN or an illegal move.
    """
    try:
        board = chess.Board(fen)
    except ValueError:
        raise ValueError("Invalid FEN") from None

    try:
        move = chess.Move.from_uci(move_uci)
    except ValueError:
        raise ValueError(f"Invalid move: {move_uci!r}") from None
    if move not in board.legal_moves:
        raise ValueError(f"Illegal move for this position: {move_uci!r}")

    mover = board.turn
    move_san = board.san(move)
    board.push(move)

    if board.is_game_over():
        if board.is_checkmate():
            eval_cp = MATE_SCORE  # the mover delivered mate
        else:
            eval_cp = 0  # draw
        return {"move_san": move_san, "reply_uci": None, "reply_san": None,
                "eval_after_cp": eval_cp, "game_over": True}

    engine = await _open_engine()
    try:
        # A bit deeper than batch analysis — this is a single interactive
        # request and the reply is shown as "the" punish
        info = await engine.analyse(board, chess.engine.Limit(
            depth=settings.ANALYSIS_DEPTH + 4, time=1.0))
    finally:
        await engine.quit()

    reply = (info.get("pv") or [None])[0]
    eval_cp = info["score"].pov(mover).score(mate_score=MATE_SCORE)
    return {
        "move_san": move_san,
        "reply_uci": reply.uci() if reply else None,
        "reply_san": board.san(reply) if reply else None,
        "eval_after_cp": eval_cp,
        "game_over": False,
    }


async def already_analyzed_ids(user_id: int, game_ids: list[str]) -> set:
    """Return the subset of game_ids already analyzed for this user."""
    if not game_ids:
        return set()
    async with async_session() as db:
        rows = await db.scalars(
            select(AnalyzedGame.lichess_game_id).where(
                AnalyzedGame.user_id == user_id,
                AnalyzedGame.lichess_game_id.in_(game_ids),
            )
        )
        return set(rows.all())
