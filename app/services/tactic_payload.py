"""
The board payload of one tactic and card type (specs/features/03-tactics, D7), shared by the
review queue (`/reviews/tactic`, with the tactic's cards) and Woodpecker drills (no cards).
"""
import json
from datetime import date

import chess
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.db_models import AnalyzedGame, ReviewCard, ReviewLog, Tactic, User
from ..models.schemas import (
    TacticAiExplanation,
    TacticHistory,
    TacticHistoryDay,
    TacticMove,
    TacticPractice,
    TacticTeach,
    TacticTeachMove,
)
from .progress_service import local_date

# Grades that count as a right answer ("easy" is from before right/wrong answers)
RIGHT_GRADES = ("good", "easy")
# The most days the history strip shows
HISTORY_DAYS = 20
# Tactics of one game this close (in plies) are the same game moment
TACTIC_CLOSE_PLIES = 2

# (tactic id, game id, ply): where a tactic happened
Moment = tuple[int, int, int]


def moment(tactic: Tactic) -> Moment:
    return (tactic.id, tactic.game_id, tactic.ply)


def same_moment(a: Moment, b: Moment) -> bool:
    """Whether two tactics are from the same game moment: the same tactic, or the same
    game within TACTIC_CLOSE_PLIES (specs/features/03-tactics/tactics-polish.md, S)."""
    return a[0] == b[0] or (a[1] == b[1] and abs(a[2] - b[2]) <= TACTIC_CLOSE_PLIES)


def push_legal(board: chess.Board, uci: str) -> None:
    """Play a stored move, raising ValueError when it isn't legal there (push alone
    would silently play an illegal one)."""
    move = chess.Move.from_uci(uci)
    if move not in board.legal_moves:
        raise ValueError(f"{uci} is not legal in {board.fen()}")
    board.push(move)


def tactic_moves(
    tactic: Tactic, card_type: str, cards: dict[int, ReviewCard], due_ids: set[int],
) -> tuple[chess.Board, list[TacticMove]]:
    """The start position and the moves of one card type's practice. find: the line from
    the position the user faced; spot: from after the user's move (the opponent's tactic);
    avoid: the one move, any safe move accepted. `cards` maps step -> that type's card."""
    board = chess.Board(tactic.fen_before)
    if card_type == "avoid":
        card = cards.get(0)
        push_legal(board.copy(), tactic.best_uci)
        accepted = json.loads(tactic.avoid_moves) if tactic.avoid_moves else [tactic.best_uci]
        return board, [TacticMove(
            uci=tactic.best_uci, san=tactic.best_san, by="trainee", fen_before=board.fen(),
            card_id=card.id if card else None, graded=bool(card and card.id in due_ids),
            accepted=accepted,
        )]
    if card_type == "spot":
        push_legal(board, tactic.played_uci)
    start = board.copy()
    out: list[TacticMove] = []
    step = 0
    for ply in json.loads(tactic.line).get("plies", []):
        fen_before = board.fen()
        if ply.get("accepted") is not None:
            card = cards.get(step)
            out.append(TacticMove(
                uci=ply["uci"], san=ply["san"], by="trainee", fen_before=fen_before,
                card_id=card.id if card else None, graded=bool(card and card.id in due_ids),
                accepted=ply["accepted"],
            ))
            step += 1
        else:
            # The other side's reply, played automatically (a line may end on one)
            out.append(TacticMove(uci=ply["uci"], san=ply["san"], by="other",
                                  fen_before=fen_before, card_id=None, graded=False,
                                  accepted=None))
        push_legal(board, ply["uci"])
    return start, out


def teach_payload(tactic: Tactic) -> TacticTeach:
    """The teaching card of a tactic (teach-first.md, T1): missed -> the winning line from the
    position the user faced; allowed -> the game move, then the opponent's winning line.
    Raises ValueError (like `tactic_moves`) when a stored move isn't legal."""
    board = chess.Board(tactic.fen_before)
    push_legal(board.copy(), tactic.best_uci)
    line: list[TacticTeachMove] = []
    if tactic.outcome == "allowed":
        line.append(TacticTeachMove(uci=tactic.played_uci, san=tactic.played_san))
        push_legal(board, tactic.played_uci)
    for ply in json.loads(tactic.line).get("plies", []):
        push_legal(board, ply["uci"])
        line.append(TacticTeachMove(uci=ply["uci"], san=ply["san"]))
    return TacticTeach(
        outcome=tactic.outcome, fen=tactic.fen_before, played_uci=tactic.played_uci,
        played_san=tactic.played_san, better_uci=tactic.best_uci, better_san=tactic.best_san,
        line=line,
    )


async def tactic_history(db: AsyncSession, user: User, tactic_id: int) -> TacticHistory:
    """The user's answers so far on any card of this tactic (any card type, any step), for
    the review board (specs/features/03-tactics/progress-stats.md D4)."""
    logs = (await db.execute(
        select(ReviewLog.grade, ReviewLog.reviewed_at)
        .join(ReviewCard, ReviewCard.id == ReviewLog.card_id)
        .where(ReviewLog.user_id == user.id, ReviewCard.kind == "tactic",
               ReviewCard.tactic_id == tactic_id)
    )).all()
    wrong = [at for grade, at in logs if grade == "again"]
    by_day: dict[date, list[int]] = {}  # local day -> [right, wrong]
    for grade, at in logs:
        by_day.setdefault(local_date(at, user.timezone), [0, 0])[
            0 if grade in RIGHT_GRADES else 1] += 1
    days = [TacticHistoryDay(date=day.isoformat(), right=r, wrong=w)
            for day, (r, w) in sorted(by_day.items())][-HISTORY_DAYS:]
    return TacticHistory(
        times=len(by_day),
        days=days,
        answers=len(logs),
        right=sum(1 for grade, _ in logs if grade in RIGHT_GRADES),
        last_wrong_at=max(wrong).isoformat() if wrong else None,
    )


def ai_explanation(tactic: Tactic) -> TacticAiExplanation | None:
    """Claude's explanation, when both parts exist and were written for the tactic as it
    is now (one from an older detector version may not fit its move or line)."""
    if (tactic.ai_best_move and tactic.ai_your_move
            and tactic.ai_detector_version == tactic.detector_version):
        return TacticAiExplanation(best_move=tactic.ai_best_move, your_move=tactic.ai_your_move)
    return None


async def tactic_payload(
    db: AsyncSession, tactic: Tactic, card_type: str,
    cards: dict[int, ReviewCard] | None = None, due_ids: set[int] | None = None,
) -> TacticPractice:
    """One (tactic, card type)'s practice. Without cards every trainee move has no card and
    isn't graded. Raises ValueError, AssertionError or KeyError when the stored FEN or line
    can't be replayed."""
    start, moves = tactic_moves(tactic, card_type, cards or {}, due_ids or set())
    game = await db.get(AnalyzedGame, tactic.game_id)
    user_color = game.user_color
    trainee = user_color if card_type != "spot" else (
        "black" if user_color == "white" else "white")
    return TacticPractice(
        tactic_id=tactic.id, card_type=card_type, trainee_color=trainee,
        start_fen=start.fen(), moves=moves, themes=json.loads(tactic.themes),
        explanation=tactic.explanation, played_san=tactic.played_san,
        played_uci=tactic.played_uci,
        lichess_game_id=game.lichess_game_id,
        move_number=(tactic.ply + 1) // 2,
        opponent=game.black_name if user_color == "white" else game.white_name,
        played_at=game.played_at.isoformat(),
        ai_explanation=ai_explanation(tactic),
    )
