"""Detecting a missed endgame in one game (specs/features/04-endgames/design.md D3, D4).

`check_game()` replays a game, finds where the endgame began and, when the stored evals say
the user once stood better than the game ended, re-evaluates the window at `ENDGAME_DEPTH`
(the tablebase first at ≤ 7 pieces) and looks for the user move that let the result go
(`endgame_outcome.find_mistake`). At most one `Endgame` row per game.

Every engine and tablebase call happens before anything is written to the caller's session:
`Tablebase.probe()` writes its cache in a session of its own, which would wait on SQLite's write
lock if the caller's session already held uncommitted writes. The caller commits.
"""

import json
import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import chess
import chess.engine
from sqlalchemy import delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..config import settings
from ..models.db_models import (
    AnalyzedGame,
    Endgame,
    ReviewCard,
    ReviewLog,
    Tactic,
    User,
    new_review_card,
)
from .endgame_outcome import (
    CLOCK_ENDINGS,
    RANK,
    Result,
    expected_from_cp,
    expected_from_tb,
    find_mistake,
    flip_tb,
    user_result,
)
from .endgame_outcome import ending_type as ending_type_of
from .game_phase import game_phase
from .progress_service import last_months, month_of
from .tablebase import MAX_PIECES, Tablebase
from .tactics_service import MATE_CP, clamp_cp

logger = logging.getLogger(__name__)

# Bump when the detection rules change: games checked with an older version are checked again,
# their row updated in place or deleted (D3).
ENDGAME_DETECTOR_VERSION = 1

LINE_PLIES = 10  # moves kept after the better move

# An item's card type by its target (R6)
CARD_TYPES = {"win": "convert", "draw": "hold"}


def in_tactics(game_id, ply):
    """EXISTS clause: a missed or allowed tactic with a named theme on this move (R6.1, D10).

    Such an item gets no endgame card: the tactics trainer already drills it. Takes values or
    columns (`Endgame.game_id`, `Endgame.ply`, correlated)."""
    return exists().where(
        Tactic.game_id == game_id,
        Tactic.ply == ply,
        Tactic.outcome.in_(("missed", "allowed")),
        func.json_array_length(Tactic.themes) > 0,
    )


def new_endgame_card(row: Endgame) -> ReviewCard:
    """The item's one card (D10): kind "endgame", "convert" or "hold", step 0."""
    return new_review_card(user_id=row.user_id, kind="endgame",
                           card_type=CARD_TYPES[row.target], endgame_id=row.id)


@dataclass
class _Verdict:
    result: Result | None
    cp: int | None  # user's side, unclamped; None when the tablebase spoke
    tb: str | None  # tablebase category, user's side
    best_uci: str | None
    pv: list[str] = field(default_factory=list)  # engine PV after best_uci (engine only)


def _terminal(board: chess.Board, user_color: chess.Color) -> _Verdict | None:
    """The verdict on a finished game, without the engine; None if it isn't over."""
    if board.is_checkmate():
        lost = board.turn == user_color
        return _Verdict("loss" if lost else "win", -MATE_CP if lost else MATE_CP, None, None)
    if board.is_stalemate() or board.is_insufficient_material():
        return _Verdict("draw", 0, None, None)
    return None


async def _verdict(engine, tb: Tablebase | None, db: AsyncSession, board: chess.Board,
                   user_color: chess.Color) -> _Verdict:
    over = _terminal(board, user_color)
    if over is not None:
        return over
    if tb is not None and len(board.piece_map()) <= MAX_PIECES:
        answer = await tb.probe(db, board)
        if answer is not None:
            category = answer.category if board.turn == user_color else flip_tb(answer.category)
            result = expected_from_tb(category)
            if result != "engine":
                best = answer.moves[0].uci if answer.moves else None
                return _Verdict(result, None, category, best)
    info = await engine.analyse(board, chess.engine.Limit(depth=settings.ENDGAME_DEPTH))
    cp = info["score"].pov(user_color).score(mate_score=MATE_CP)
    pv = [move.uci() for move in info.get("pv", [])]
    return _Verdict(expected_from_cp(cp), cp, None, pv[0] if pv else None, pv[1:LINE_PLIES + 1])


async def classify(
    engine, tb: Tablebase | None, db: AsyncSession, board: chess.Board, user_color: chess.Color
) -> tuple[Result | None, int | None, str | None, str | None]:
    """(expected result, engine cp, tablebase category, best move UCI), all from the user's side.

    The tablebase first when ≤ 7 pieces and it knows the position; else the engine at
    `ENDGAME_DEPTH`. A finished game (mate, stalemate, insufficient material) needs neither.
    """
    v = await _verdict(engine, tb, db, board, user_color)
    return v.result, v.cp, v.tb, v.best_uci


async def _tb_line(tb: Tablebase, db: AsyncSession, board: chess.Board) -> list[str]:
    """The tablebase's first moves from `board`, up to LINE_PLIES, while it answers."""
    board = board.copy(stack=False)
    line: list[str] = []
    while len(line) < LINE_PLIES and not board.is_game_over():
        answer = await tb.probe(db, board)
        if answer is None or not answer.moves:
            break
        move = chess.Move.from_uci(answer.moves[0].uci)
        if move not in board.legal_moves:
            break
        line.append(move.uci())
        board.push(move)
    return line


def _first_endgame_ply(positions: list[dict]) -> tuple[int, list[chess.Board]] | None:
    """(first ply after which the position is an endgame, boards after each ply 0..N)."""
    board = chess.Board()
    boards = [board.copy(stack=False)]
    first: int | None = None
    for ply, pos in enumerate(positions, start=1):
        board.push_uci(pos["uci"])
        boards.append(board.copy(stack=False))
        if first is None and game_phase(board, ply) == "endgame":
            first = ply
    return None if first is None else (first, boards)


def _stored_expected(game: AnalyzedGame, positions: list[dict], k: int) -> Result | None:
    """The expected result of the position after ply k from the stored (depth-12) eval."""
    cp = game.initial_eval_cp if k == 0 else positions[k - 1].get("eval_cp")
    return None if cp is None else expected_from_cp(cp)


def expected_at_endgame(game: AnalyzedGame) -> Result | None:
    """The expected result at the game's first endgame position from its stored eval (D8).

    Cheap: no engine, no tablebase. None when the game never reaches an endgame, has no
    moves or no eval there, the eval is in the gap, or the stored moves don't replay.
    """
    if not game.positions:
        return None
    positions = json.loads(game.positions)
    try:
        found = _first_endgame_ply(positions)
    except (ValueError, KeyError, TypeError):
        logger.warning(f"Game {game.id}: stored moves don't replay")
        return None
    return None if found is None else _stored_expected(game, positions, found[0])


MIN_MONTH_GAMES = 2  # a month's rate needs at least this many games


def _rate(part: int, whole: int) -> float | None:
    return round(100 * part / whole, 1) if whole >= MIN_MONTH_GAMES else None


async def conversion_by_month(
    db: AsyncSession, user: User, now_utc: datetime, months: int = 12
) -> list[dict]:
    """Endgame conversion per calendar month (user's timezone), oldest first (D8).

    A game counts in the month it was played when its first endgame position's stored eval
    expects a win (`win_games`, `won` if won) or a draw (`draw_games`, `held` if drawn or won).
    A game that ended worse than expected on the clock counts in `clock_losses` only.
    """
    month_keys = last_months(now_utc, user.timezone, months)
    in_window = set(month_keys)
    # A day of slack either side of the window's UTC bounds covers any timezone.
    first = datetime.strptime(month_keys[0] + "-01", "%Y-%m-%d") - timedelta(days=1)
    games = (await db.scalars(
        select(AnalyzedGame).where(
            AnalyzedGame.user_id == user.id,
            AnalyzedGame.positions.is_not(None),
            AnalyzedGame.played_at >= first,
        )
    )).all()
    counts: dict[str, Counter] = {m: Counter() for m in month_keys}
    for game in games:
        month = month_of(game.played_at, user.timezone)
        if month not in in_window:
            continue
        expected = expected_at_endgame(game)
        if expected not in ("win", "draw"):
            continue
        actual = user_result(game.result, game.user_color)
        c = counts[month]
        if game.termination in CLOCK_ENDINGS and RANK[actual] < RANK[expected]:
            c["clock_losses"] += 1
        elif expected == "win":
            c["win_games"] += 1
            c["won"] += actual == "win"
        else:
            c["draw_games"] += 1
            c["held"] += actual != "loss"
    return [
        {"month": m, "win_games": c["win_games"], "won": c["won"],
         "win_rate": _rate(c["won"], c["win_games"]),
         "draw_games": c["draw_games"], "held": c["held"],
         "held_rate": _rate(c["held"], c["draw_games"]),
         "clock_losses": c["clock_losses"]}
        for m, c in counts.items()
    ]


async def _find(
    db: AsyncSession, engine, tb: Tablebase | None, game: AnalyzedGame
) -> dict | None:
    """D3 steps 1-5: the Endgame row's values, or None. Reads only, never writes."""
    if game.termination in CLOCK_ENDINGS or not game.positions:
        return None
    positions = json.loads(game.positions)
    found = _first_endgame_ply(positions)
    if found is None:
        return None
    endgame_ply, boards = found

    user_color = chess.WHITE if game.user_color == "white" else chess.BLACK
    first_user_ply = 1 if user_color == chess.WHITE else 2
    # The window starts at the user's last move at or before the one that made the endgame,
    # so a trade into a lost endgame counts (R2.2).
    if endgame_ply < first_user_ply:
        return None
    start = endgame_ply - ((endgame_ply - first_user_ply) % 2)
    last = len(positions)
    actual = user_result(game.result, game.user_color)

    # Screen with the stored evals: no position better than the game ended → no item.
    if not any(
        (r := _stored_expected(game, positions, k)) is not None and RANK[r] > RANK[actual]
        for k in range(start - 1, last + 1)
    ):
        return None

    verdicts = {k: await _verdict(engine, tb, db, boards[k], user_color)
                for k in range(start - 1, last + 1)}
    steps = [
        (ply, (ply - first_user_ply) % 2 == 0, verdicts[ply - 1].result, verdicts[ply].result)
        for ply in range(start, last + 1)
    ]
    # A user move that was the engine's best (or has no best to name) isn't a mistake, whatever
    # two separate searches made of the positions around it: unblame it and look again.
    while True:
        mistake = find_mistake(steps)
        if mistake is None:
            return None
        index, target = mistake
        ply = steps[index][0]
        best_uci = verdicts[ply - 1].best_uci
        if best_uci is not None and best_uci != positions[ply - 1]["uci"]:
            break
        logger.debug(f"Game {game.id}: ply {ply} was the best move or has none, not a mistake")
        steps[index] = (ply, False, steps[index][2], steps[index][3])
    if RANK[actual] >= RANK[target]:
        return None

    before, after = verdicts[ply - 1], verdicts[ply]
    board = boards[ply - 1]
    played = chess.Move.from_uci(positions[ply - 1]["uci"])
    best = chess.Move.from_uci(before.best_uci)
    if before.tb is not None and tb is not None:
        after_best = board.copy(stack=False)
        after_best.push(best)
        line = await _tb_line(tb, db, after_best)
    else:
        line = before.pv
    return {
        "ply": ply,
        "fen_start": board.fen(),
        "target": target,
        "actual": actual,
        "played_uci": played.uci(),
        "played_san": board.san(played),
        "best_uci": best.uci(),
        "best_san": board.san(best),
        "line": json.dumps(line),
        "eval_before_cp": None if before.cp is None else clamp_cp(before.cp),
        "eval_after_cp": None if after.cp is None else clamp_cp(after.cp),
        "tb_before": before.tb,
        "tb_after": after.tb,
        "ending_type": ending_type_of(board),
    }


async def check_game(
    db: AsyncSession, engine, tb: Tablebase | None, game: AnalyzedGame
) -> Endgame | None:
    """Detect, store or remove one game's missed endgame (D3); returns the row or None.

    A game whose termination isn't known yet is left for later (version untouched). Otherwise
    the game's row is created, updated in place (same id, so cards and logs survive) or deleted,
    and `game.endgames_version` is set. All engine and tablebase work comes first.
    """
    if game.termination is None:
        return None
    values = await _find(db, engine, tb, game)

    row = await db.scalar(
        select(Endgame).where(Endgame.game_id == game.id).options(selectinload(Endgame.cards))
    )
    if values is None:
        if row is not None:
            # The card goes with the row (cascade); its history first
            card_ids = [card.id for card in row.cards]
            if card_ids:
                await db.execute(delete(ReviewLog).where(ReviewLog.card_id.in_(card_ids)))
            await db.delete(row)
    elif row is None:
        row = Endgame(user_id=game.user_id, game_id=game.id, cards=[],
                      detector_version=ENDGAME_DETECTOR_VERSION, **values)
        db.add(row)
    else:
        if (row.ply, row.best_uci) != (values["ply"], values["best_uci"]):
            # Another move: the old explanation no longer fits
            row.explanation = row.explanation_model = row.explanation_version = None
        for column, value in values.items():
            setattr(row, column, value)
        row.detector_version = ENDGAME_DETECTOR_VERSION
    game.endgames_version = ENDGAME_DETECTOR_VERSION
    await db.flush()
    if values is not None:
        await _keep_card(db, row)
    return None if values is None else row


async def _keep_card(db: AsyncSession, row: Endgame) -> None:
    """The row's card follows its target, in place (same id, FSRS state and logs); a row
    without one gets it unless a themed tactic drills the same move (R6.1). A card already
    made is never removed for a later tactic."""
    if row.cards:
        for card in row.cards:
            card.card_type = CARD_TYPES[row.target]
    elif not await db.scalar(select(in_tactics(row.game_id, row.ply))):
        row.cards.append(new_endgame_card(row))
    await db.flush()
