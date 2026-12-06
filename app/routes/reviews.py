"""
Spaced-repetition review routes: due queue, answering cards, queue stats.
"""
import json
import logging
from datetime import UTC, datetime, time, timedelta

import chess
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, literal_column, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..db import get_db
from ..models.db_models import (
    CARD_SOURCE_COLUMNS,
    TRAINED,
    AnalyzedGame,
    Blunder,
    OpeningCourse,
    OpeningName,
    RepertoireMove,
    ReviewCard,
    ReviewLog,
    Tactic,
    TheoryMove,
    User,
)
from ..models.schemas import (
    DeviationCardPayload,
    EndgamePractice,
    LineMove,
    LinePractice,
    OpeningCardPayload,
    OpeningLabel,
    ReviewAnswerRequest,
    ReviewCardResponse,
    ReviewStatsResponse,
    TacticPractice,
)
from ..services.course_service import MoveOption, also_good
from ..services.engine_lines import cached_engine_lines
from ..services.explanation_service import preferred_explanation
from ..services.masters_service import MastersBook, is_theory
from ..services.repertoire_service import line_to, reachable
from ..services.srs_service import apply_answer
from ..services.tactic_payload import (
    moment,
    same_moment,
    tactic_history,
    tactic_payload,
    teach_payload,
)
from ..services.theory_line import out_of_theory_at
from .analysis import blunder_to_response
from .deps import get_current_user
from .openings import explanation_response
from .repertoire import _load_book, _master_moves, _masters_book

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/reviews", tags=["reviews"])


def _utcnow_naive() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


# Load each card's source with it, whatever its kind.
CARD_LOADS = (
    selectinload(ReviewCard.blunder).selectinload(Blunder.game),
    selectinload(ReviewCard.repertoire_move),
    selectinload(ReviewCard.repertoire_deviation),
    selectinload(ReviewCard.tactic),
    selectinload(ReviewCard.endgame),
)


async def _opening_label(db: AsyncSession, keys: list[str]):
    """The name of the last named position among `keys` (in line order)."""
    names = dict((await db.execute(
        select(OpeningName.position_key, OpeningName.name).where(OpeningName.position_key.in_(keys))
    )).all())
    ecos = dict((await db.execute(
        select(OpeningName.position_key, OpeningName.eco).where(OpeningName.position_key.in_(keys))
    )).all())
    named = [k for k in keys if k in names]
    if not named:
        return None
    return OpeningLabel(eco=ecos[named[-1]], name=names[named[-1]])


def _replay(ucis: list[str]) -> tuple[chess.Board, list[str], list[str]]:
    """Board after the moves, their SAN, and the position keys passed (start included)."""
    board = chess.Board()
    sans, keys = [], [board.epd()]
    for uci in ucis:
        move = chess.Move.from_uci(uci)
        sans.append(board.san(move))
        board.push(move)
        keys.append(board.epd())
    return board, sans, keys


async def _opening_payload(db, card, contexts) -> OpeningCardPayload | None:
    row = card.repertoire_move
    if row is None:
        return None
    ctx_key = (row.user_id, row.color)
    if ctx_key not in contexts:
        moves = dict((await db.execute(
            select(RepertoireMove.position_key, RepertoireMove.move_uci).where(
                RepertoireMove.user_id == row.user_id, RepertoireMove.color == row.color,
                TRAINED)
        )).all())
        contexts[ctx_key] = (moves, reachable(row.color, moves))
    moves, parents = contexts[ctx_key]
    line = line_to(row.position_key, moves, parents)
    if line is None:
        return None
    board, sans, keys = _replay(line)
    fen = board.fen()
    board.push(chess.Move.from_uci(row.move_uci))
    keys.append(board.epd())
    theory = await db.scalar(select(TheoryMove.line_name).where(
        TheoryMove.position_key == row.position_key, TheoryMove.move_uci == row.move_uci))
    explanation = await preferred_explanation(db, row.position_key, row.move_uci)
    return OpeningCardPayload(
        color=row.color, line=sans, fen=fen, answer_uci=row.move_uci, answer_san=row.move_san,
        opening=await _opening_label(db, keys), theory_line=theory,
        explanation=explanation_response(explanation) if explanation else None,
    )


async def _deviation_payload(db, card) -> DeviationCardPayload | None:
    dev = card.repertoire_deviation
    if dev is None or dev.punish_uci is None:
        return None
    game = await db.get(AnalyzedGame, dev.game_id)
    if game is None or game.positions is None:
        return None
    ucis = [p["uci"] for p in json.loads(game.positions)[:dev.ply]]
    if len(ucis) < dev.ply:
        return None
    board, sans, keys = _replay(ucis)
    try:
        answer = chess.Move.from_uci(dev.punish_uci)
        answer_san = board.san(answer)
    except (ValueError, AssertionError):
        return None
    return DeviationCardPayload(
        color=game.user_color, line=sans, fen=board.fen(), opponent_move_san=sans[-1],
        answer_uci=dev.punish_uci, answer_san=answer_san, opening=await _opening_label(db, keys),
        lichess_game_id=game.lichess_game_id, played_at=game.played_at.isoformat(),
    )


async def cards_to_responses(db: AsyncSession, cards) -> list[ReviewCardResponse]:
    """Cards (loaded with CARD_LOADS) in the API shape, with each kind's payload."""
    contexts: dict = {}
    out = []
    for card in cards:
        response = ReviewCardResponse(
            card_id=card.id, kind=card.kind, card_type=card.card_type, step=card.step,
            due_at=card.due_at.isoformat(), repetitions=card.repetitions, lapses=card.lapses,
        )
        if card.kind == "blunder" and card.blunder is not None:
            response.blunder = blunder_to_response(card.blunder)
        elif card.kind == "opening":
            response.opening = await _opening_payload(db, card, contexts)
        elif card.kind == "deviation":
            response.deviation = await _deviation_payload(db, card)
        out.append(response)
    return out


# A training item is identified by (kind, source id). These helpers group
# cards by that key, so an item with several cards (avoid + punish, or one
# card per move of a line) is one unit for the daily new-item limit.
ItemKey = tuple[str, int]


def _source_id_expr():
    """
    SQL expression for a card's source id, whichever kind's column holds it.
    Built in one place so each new kind only adds its column to
    CARD_SOURCE_COLUMNS. (SQLite's COALESCE needs two or more arguments,
    hence the single-column case.)
    """
    cols = [getattr(ReviewCard, name) for name in CARD_SOURCE_COLUMNS.values()]
    return cols[0] if len(cols) == 1 else func.coalesce(*cols)


async def _items_started_today(
    db: AsyncSession, user_id: int, kinds: list[str] | None = None
) -> int:
    """
    Count distinct training items whose FIRST review (across any of their
    cards) happened today. A blunder's same-day avoid+punish pair counts
    once — that's what makes an item spend a single daily-intake slot.
    A course move's card is left out: the course introduced it (no review
    log), so its first real review isn't a new item (opening-course.md).
    """
    first_review_per_card = (
        select(ReviewLog.card_id, func.min(ReviewLog.reviewed_at).label("first_at"))
        .where(ReviewLog.user_id == user_id)
        .group_by(ReviewLog.card_id)
        .subquery()
    )
    source_id = _source_id_expr()
    first_review_per_item = (
        select(
            ReviewCard.kind,
            source_id.label("source_id"),
            func.min(first_review_per_card.c.first_at).label("first_at"),
        )
        .select_from(first_review_per_card)
        .join(ReviewCard, ReviewCard.id == first_review_per_card.c.card_id)
        .outerjoin(RepertoireMove, RepertoireMove.id == ReviewCard.repertoire_move_id)
        .outerjoin(Tactic, Tactic.id == ReviewCard.tactic_id)
        .where(*_served_filter(kinds),
               or_(RepertoireMove.id.is_(None), RepertoireMove.source != "course"),
               # a taught tactic is counted by `taught_at`, not by its first answer
               Tactic.taught_at.is_(None))
        .group_by(ReviewCard.kind, source_id)
        .subquery()
    )
    today = _utcnow_naive().date().isoformat()
    answered = {
        (kind, sid) for kind, sid in (await db.execute(
            select(first_review_per_item.c.kind, first_review_per_item.c.source_id)
            .where(func.date(first_review_per_item.c.first_at) == today)
        )).all()
    }
    if kinds is None or "tactic" in kinds:
        # Tactics taught today: their teaching card was the item's start (teach-first.md)
        answered |= {("tactic", tid) for tid in (await db.scalars(
            select(Tactic.id).where(Tactic.user_id == user_id,
                                    func.date(Tactic.taught_at) == today)
        )).all()}
    return len(answered)


# How many winner steps a card's tactic has in its line (one find/spot card per step).
# A re-tag can shorten a line, leaving cards past its end: those are never served.
# It correlates on the literal `review_cards` table name, so it only works in queries
# over ReviewCard itself: never use it with aliased(ReviewCard).
_TACTIC_STEPS = literal_column(
    "(SELECT count(*) FROM tactics AS t, json_each(t.line, '$.plies') AS p"
    " WHERE t.id = review_cards.tactic_id"
    " AND json_extract(p.value, '$.accepted') IS NOT NULL)"
)


def _live_card():
    """WHERE clause: not a tactic card for a step past the end of its line (avoid is
    always step 0, whatever the line)."""
    return or_(ReviewCard.kind != "tactic", ReviewCard.card_type == "avoid",
               ReviewCard.step < _TACTIC_STEPS)


def _not_tactics(exclude: frozenset[int]) -> list:
    """WHERE clauses leaving out the cards of these tactics (none: nothing left out)."""
    if not exclude:
        return []
    return [or_(ReviewCard.tactic_id.is_(None), ReviewCard.tactic_id.not_in(exclude))]


def _trained_opening():
    """WHERE clause: not an opening card of a move no course taught (those stay
    in the database, hidden: course-openings.md)."""
    return or_(ReviewCard.kind != "opening",
               ReviewCard.repertoire_move_id.in_(select(RepertoireMove.id).where(TRAINED)))


def _of_course(course_id: int | None) -> list:
    """WHERE clauses limiting opening cards to one course's moves (None: no limit)."""
    if course_id is None:
        return []
    return [ReviewCard.repertoire_move_id.in_(
        select(RepertoireMove.id).where(RepertoireMove.course_id == course_id))]


def _served_filter(kinds: list[str] | None) -> list:
    """WHERE clauses limiting cards to the served ones of some kinds (none: every kind).
    Blunder cards are never served (03-tactics D6: they became tactic cards, or R5.2
    retired them), nor tactic steps past the end of their line."""
    clauses = [ReviewCard.kind != "blunder", _live_card(), _trained_opening()]
    if kinds:
        clauses.append(ReviewCard.kind.in_(kinds))
    return clauses


async def _fresh_item_keys(
    db: AsyncSession, user_id: int, now: datetime, quota: int, kinds: list[str] | None = None,
    exclude_tactics: frozenset[int] = frozenset(), course_id: int | None = None,
) -> list[ItemKey]:
    """
    Training items eligible for the never-reviewed ("fresh") bucket right now:
    - "leftover": already has >=1 reviewed card but a still-unreviewed
      sibling (e.g. the punish card of a pair whose avoid card was already
      graded) — free, already paid for, doesn't touch the quota.
    - "brand new": zero reviewed cards at all — consumes the quota, oldest
      first (by the item's lowest card id, i.e. creation order).

    This is the one place a later phase can give each kind its own share of
    the quota; with only blunders there's nothing to balance yet.
    """
    source_id = _source_id_expr()
    started = {
        (kind, sid) for kind, sid in (await db.execute(
            select(ReviewCard.kind, source_id)
            .where(ReviewCard.user_id == user_id, ReviewCard.last_reviewed_at.is_not(None),
                   *_served_filter(kinds))
            .distinct()
        )).all()
    }

    candidates = [
        (kind, sid) for kind, sid in (await db.execute(
            select(ReviewCard.kind, source_id)
            .where(
                ReviewCard.user_id == user_id,
                ReviewCard.due_at <= now,
                ReviewCard.last_reviewed_at.is_(None),
                *_served_filter(kinds),
                *_not_tactics(exclude_tactics),
                *_of_course(course_id),
            )
            .group_by(ReviewCard.kind, source_id)
            .order_by(func.min(ReviewCard.id))
        )).all()
    ]

    leftover = [key for key in candidates if key in started]
    brand_new = [key for key in candidates if key not in started][:quota]
    return leftover + brand_new


def _fresh_cards_stmt(user_id: int, now: datetime, item_keys: list[ItemKey]):
    """
    Never-reviewed, due cards belonging to the given items. An item's cards
    come out together, in card_type then step order — for blunders that is
    avoid before punish.
    """
    source_id = _source_id_expr()
    return (
        select(ReviewCard)
        .where(
            ReviewCard.user_id == user_id,
            tuple_(ReviewCard.kind, source_id).in_(item_keys),
            ReviewCard.due_at <= now,
            ReviewCard.last_reviewed_at.is_(None),
            _live_card(),
        )
        .order_by(ReviewCard.kind, source_id, ReviewCard.card_type, ReviewCard.step)
    )


async def _due_card_list(
    db: AsyncSession, user: User, limit: int, kind: list[str] | None, extra_new: int,
    exclude_tactics: frozenset[int] = frozenset(), course_id: int | None = None,
) -> list[ReviewCard]:
    """The due queue (see due_cards): seen cards first, then new items within
    today's allowance. `exclude_tactics` leaves those tactics out (ones that failed to
    build), without them taking a new-item slot; `course_id` keeps one course's
    opening cards only."""
    now = _utcnow_naive()

    seen = (await db.scalars(
        select(ReviewCard)
        .where(
            ReviewCard.user_id == user.id,
            ReviewCard.due_at <= now,
            ReviewCard.last_reviewed_at.is_not(None),
            *_served_filter(kind),
            *_not_tactics(exclude_tactics),
            *_of_course(course_id),
        )
        .options(*CARD_LOADS)
        .order_by(ReviewCard.due_at)
        .limit(limit)
    )).all()

    cards = list(seen)
    remaining_slots = limit - len(cards)
    if remaining_slots > 0:
        started_today = await _items_started_today(db, user.id, kind)
        # extra_new raises today's allowance; items reviewed under it count
        # against it like any other, so it doesn't reopen on every refresh
        quota = max(0, user.max_new_per_day + extra_new - started_today)
        item_keys = await _fresh_item_keys(db, user.id, now, quota, kind, exclude_tactics,
                                           course_id)
        if item_keys:
            fresh = (await db.scalars(
                _fresh_cards_stmt(user.id, now, item_keys)
                .options(*CARD_LOADS)
                .limit(remaining_slots)
            )).all()
            cards.extend(fresh)

    return cards


@router.get("/due", response_model=list[ReviewCardResponse])
async def due_cards(
    limit: int = Query(20, ge=1, le=100),
    kind: list[str] | None = Query(None, description="Only these kinds of card (repeatable)"),
    extra_new: int = Query(0, ge=0, le=100, description="New items past today's limit ('review more')"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[ReviewCardResponse]:
    """
    Cards to work on now: previously-seen due cards (always served, most
    overdue first), then never-reviewed training items up to the user's
    max_new_per_day — counting new cards already started today against the
    quota. With `kind`, only those kinds, and the daily limit applies to them
    alone (so tactics don't use up the openings' new cards). `extra_new`
    lets that many more new items in, for a player who wants to keep going.
    """
    cards = await _due_card_list(db, user, limit, kind, extra_new)
    return await cards_to_responses(db, cards)


@router.post("/{card_id}", response_model=ReviewCardResponse)
async def answer_card(
    card_id: int,
    answer: ReviewAnswerRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReviewCardResponse:
    """Record a right or wrong answer and reschedule the card (wrong starts it over)."""
    card = await db.scalar(
        select(ReviewCard)
        .where(ReviewCard.id == card_id, ReviewCard.user_id == user.id)
        .options(*CARD_LOADS)
    )
    if card is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review card {card_id} not found",
        )

    apply_answer(card, answer.correct)
    grade = "good" if answer.correct else "again"
    db.add(ReviewLog(user_id=user.id, card_id=card.id, grade=grade))
    await db.commit()

    return (await cards_to_responses(db, [card]))[0]


@router.get("/stats", response_model=ReviewStatsResponse)
async def review_stats(
    kind: list[str] | None = Query(None, description="Only these kinds of card (repeatable)"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReviewStatsResponse:
    """Summary counts for the review queue, respecting the daily new-card cap.
    With `kind`, only those kinds, with their own daily limit (as `/due`)."""
    now = _utcnow_naive()
    seen_due = await db.scalar(
        select(func.count(ReviewCard.id)).where(
            ReviewCard.user_id == user.id,
            ReviewCard.due_at <= now,
            ReviewCard.last_reviewed_at.is_not(None),
            *_served_filter(kind),
        )
    )
    started_today = await _items_started_today(db, user.id, kind)
    new_remaining = max(0, user.max_new_per_day - started_today)
    item_keys = await _fresh_item_keys(db, user.id, now, new_remaining, kind)
    new_due = 0
    if item_keys:
        new_due = await db.scalar(
            select(func.count()).select_from(_fresh_cards_stmt(user.id, now, item_keys).subquery())
        ) or 0

    total_cards = await db.scalar(
        select(func.count(ReviewCard.id)).where(ReviewCard.user_id == user.id, *_served_filter(kind))
    )
    total_blunders = await db.scalar(
        select(func.count(Blunder.id)).where(Blunder.user_id == user.id)
    )
    return ReviewStatsResponse(
        due_now=(seen_due or 0) + new_due,
        new_remaining_today=new_remaining,
        total_cards=total_cards or 0,
        total_blunders=total_blunders or 0,
    )


# --- Practising whole lines (repertoire-builder.md, "Revisions") -------------

LINE_MAX_PLIES = 60


@router.get("/line", response_model=LinePractice | None)
async def next_line(
    request: Request,
    extra_new: int = Query(0, ge=0, le=100, description="New moves past today's limit"),
    course_id: int | None = Query(None, description="Only this course's variations"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> LinePractice | None:
    """
    The next line to practise: from the start to the end of the branch that
    holds the most urgent due opening card. The user plays every one of their
    moves; due ones are graded (one card each), the rest are played for
    context. With `course_id`, only that course's cards are graded and the
    line stays on that course's moves (a 404 if it isn't the user's course).
    None when no opening card is due.
    """
    course = None
    if course_id is not None:
        course = await db.get(OpeningCourse, course_id)
        if course is None or course.user_id != user.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such course")
    due = await _due_card_list(db, user, 100, ["opening"], extra_new, course_id=course_id)
    due = [c for c in due if c.repertoire_move is not None]
    if not due:
        return None
    color = due[0].repertoire_move.color
    rows = (await db.scalars(
        select(RepertoireMove)
        .where(RepertoireMove.user_id == user.id, RepertoireMove.color == color, TRAINED)
        .options(selectinload(RepertoireMove.cards))
        .order_by(RepertoireMove.id)
    )).all()
    return await _line_practice(db, color, rows, due, course_id, _masters_book(request))


def course_scope(color: str, rows, course_id: int | None) -> set[str] | None:
    """The positions a course's lines pass through: its moves' positions and every
    position on the way to them (other courses' moves on a shared start
    included). None: no course, no limit."""
    if course_id is None:
        return None
    moves = {r.position_key: r.move_uci for r in rows}
    parents = reachable(color, moves)
    scope: set[str] = set()
    for r in rows:
        if r.course_id != course_id:
            continue
        node = r.position_key
        while node is not None and node not in scope:
            scope.add(node)
            node = parents.get(node)
    return scope


async def _line_practice(
    db, color: str, rows, due, course_id: int | None, book: MastersBook | None = None,
) -> LinePractice | None:
    """The line through the most urgent of `due` (opening cards of `color`), to the
    end of its branch, within `course_id`'s lines when given."""
    due_ids = {c.id for c in due}
    by_key = {r.position_key: r for r in rows}
    moves = {r.position_key: r.move_uci for r in rows}
    parents = reachable(color, moves)
    scope = course_scope(color, rows, course_id)
    user_turn = chess.WHITE if color == "white" else chess.BLACK

    # Positions on the way to a due move, so a branch is chosen that has one
    toward_due: set[str] = set()
    for card in due:
        if card.repertoire_move.color != color:
            continue
        node = card.repertoire_move.position_key
        while node is not None and node not in toward_due:
            toward_due.add(node)
            node = parents.get(node)

    first = due[0].repertoire_move
    path = line_to(first.position_key, moves, parents)
    if path is None:
        return None
    board = chess.Board()
    for uci in path:
        board.push(chess.Move.from_uci(uci))
    # Down to the end of the branch: the user's move, then the opponent reply
    # that leads to a due move if any, else the first one built
    while len(board.move_stack) < LINE_MAX_PLIES:
        if board.turn == user_turn:
            chosen = moves.get(board.epd())
            if chosen is None or (scope is not None and board.epd() not in scope):
                break
            board.push(chess.Move.from_uci(chosen))
            continue
        options = []
        for move in board.legal_moves:
            board.push(move)
            key = board.epd()
            board.pop()
            if key in moves and key in parents and (scope is None or key in scope):
                options.append((key not in toward_due, by_key[key].id, move))
        if not options:
            break
        board.push(min(options)[2])

    # Sound alternatives at the user's moves: stored engine lines only, never a new run
    line = [m.uci() for m in board.move_stack]
    dataset, _ = await _load_book(db)
    replay = chess.Board()
    keys = []
    for move in board.move_stack:
        keys.append(replay.epd())
        replay.push(move)
    masters = await _master_moves(book, set(keys))

    async def alternatives(key: str, uci: str) -> list[str]:
        engine = await cached_engine_lines(db, key) or []
        options = [MoveOption(m.uci, i + 1, m.eval_cp,
                              is_theory(key, m.uci, masters.get(key), dataset, book is not None))
                   for i, m in enumerate(engine)]
        return also_good(options, uci)

    out: list[LineMove] = []
    replay = chess.Board()
    names: list[str] = []
    for move in board.move_stack:
        fen_before = replay.fen()
        san = replay.san(move)
        key = replay.epd()
        if replay.turn == user_turn:
            row = by_key.get(key)
            card = row.cards[0] if row is not None and row.cards else None
            expl = await preferred_explanation(db, key, move.uci())
            out.append(LineMove(
                uci=move.uci(), san=san, by="user", fen_before=fen_before,
                card_id=card.id if card else None,
                graded=bool(card and card.id in due_ids),
                new=bool(card and card.last_reviewed_at is None and card.id in due_ids),
                explanation=explanation_response(expl) if expl else None,
                also_good=await alternatives(key, move.uci()),
            ))
        else:
            out.append(LineMove(uci=move.uci(), san=san, by="opponent", fen_before=fen_before,
                                card_id=None, graded=False, new=False, explanation=None))
        replay.push(move)
        names.append(replay.epd())
    label = await _opening_label(db, names)
    return LinePractice(color=color, title=label.name if label else None, moves=out,
                        out_of_theory_at=out_of_theory_at(line, dataset, masters, book is not None))


# --- Practising tactics (specs/features/03-tactics, D7) ----------------------


# Tactics skipped in one request because their stored line or FEN can't be replayed
TACTIC_MAX_BAD = 3
# Due cards read to find one not from the same game moment as the last tactic
TACTIC_SPACING_CANDIDATES = 20
def _close(tactic: Tactic, previous: Tactic | None) -> bool:
    """Whether `tactic` is from the same game moment as `previous` (none: never)."""
    return previous is not None and same_moment(moment(tactic), moment(previous))


@router.post("/tactic/{tactic_id}/taught")
async def mark_taught(
    tactic_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """The user read a tactic's teaching card (teach-first.md, T1): its never-seen cards are
    introduced, first quiz tomorrow (no ReviewLog, no FSRS state), and `taught_at` marks the
    item as started today. Idempotent."""
    tactic = await db.get(Tactic, tactic_id)
    if tactic is None or tactic.user_id != user.id:
        raise HTTPException(status_code=404, detail="Tactic not found")
    now = _utcnow_naive()
    tomorrow = datetime.combine(now.date() + timedelta(days=1), time.min)
    if tactic.taught_at is None:
        tactic.taught_at = now
    cards = (await db.scalars(
        select(ReviewCard).where(
            ReviewCard.tactic_id == tactic.id, ReviewCard.last_reviewed_at.is_(None),
            *_served_filter(["tactic"]),
        )
    )).all()
    for card in cards:
        card.last_reviewed_at = now
        card.due_at = tomorrow
    await db.commit()
    return {"due_at": tomorrow.isoformat()}


@router.get("/tactic", response_model=TacticPractice | None)
async def next_tactic(
    extra_new: int = Query(0, ge=0, le=100, description="New tactics past today's limit"),
    after: int | None = Query(None, description="The tactic just finished (spacing)"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TacticPractice | None:
    """
    The tactic and card type holding the most urgent due tactic card (new tactics within
    today's allowance, one item per tactic, as `/due`), played as a line: every one of the
    trainee's moves, the due ones graded, the other side's replies played for them. None
    when no tactic card is due. A tactic whose stored line or FEN can't be replayed is
    logged and skipped (a few at most), so it doesn't block the queue.

    With `after` (the tactic the client just finished), a tactic from the same game moment
    (the same tactic, or its game within 2 plies) is served only when nothing
    else is due (specs/features/03-tactics/tactics-polish.md, S).
    """
    previous = await db.get(Tactic, after) if after is not None else None
    if previous is not None and previous.user_id != user.id:
        previous = None
    bad: frozenset[int] = frozenset()
    for _ in range(TACTIC_MAX_BAD + 1):
        candidates = [c for c in await _due_card_list(
            db, user, TACTIC_SPACING_CANDIDATES, ["tactic"], extra_new, bad,
        ) if c.tactic is not None]
        if not candidates:
            return None
        pick = next((c for c in candidates if not _close(c.tactic, previous)), candidates[0])
        tactic, card_type = pick.tactic, pick.card_type
        try:
            payload = await _tactic_practice(db, tactic, card_type)
            if await _is_fresh(db, tactic.id):
                payload.teach = teach_payload(tactic)
        except (ValueError, AssertionError, KeyError) as exc:
            logger.warning(f"Tactic {tactic.id} can't be replayed, skipped: {exc!r}")
            bad = bad | {tactic.id}
            continue
        payload.history = await tactic_history(db, user, tactic.id)
        return payload
    return None


# The most endgame cards read to count the due ones (one card per endgame)
ENDGAME_DUE_MAX = 1000


@router.get("/endgame", response_model=EndgamePractice | None)
async def next_endgame(
    extra_new: int = Query(0, ge=0, le=100, description="New endgames past today's limit"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EndgamePractice | None:
    """The most urgent due endgame card (new ones within today's allowance, as `/due`), to
    be played out from its start (04-endgames D10). Ending type and explanation are left
    out: `/endgames/{id}/reveal` gives them after the graded run. None when none is due."""
    due = await _due_card_list(db, user, ENDGAME_DUE_MAX, ["endgame"], extra_new)
    due = [c for c in due if c.endgame is not None]
    if not due:
        return None
    card, eg = due[0], due[0].endgame
    game = await db.get(AnalyzedGame, eg.game_id)
    return EndgamePractice(
        card_id=card.id, endgame_id=eg.id, fen_start=eg.fen_start, target=eg.target,
        player_color=game.user_color,
        played_at=game.played_at.isoformat(),
        opponent=game.black_name if game.user_color == "white" else game.white_name,
        due_count=len({c.endgame_id for c in due}),
    )


async def _is_fresh(db: AsyncSession, tactic_id: int) -> bool:
    """Whether no served card of the tactic was ever reviewed or introduced (teach-first.md, T1):
    the item is new, so it is taught before it is quizzed."""
    seen = await db.scalar(
        select(ReviewCard.id).where(
            ReviewCard.tactic_id == tactic_id, ReviewCard.last_reviewed_at.is_not(None),
            *_served_filter(["tactic"]),
        ).limit(1)
    )
    return seen is None


async def _tactic_practice(db: AsyncSession, tactic: Tactic, card_type: str) -> TacticPractice:
    """One (tactic, card type)'s practice. Raises ValueError, AssertionError or KeyError when the
    stored FEN or line can't be replayed."""
    now = _utcnow_naive()
    # The picked item is allowed (seen, leftover or within the quota), so all of this card
    # type's due cards on live steps are graded
    of_type = (await db.scalars(
        select(ReviewCard).where(
            ReviewCard.tactic_id == tactic.id, ReviewCard.card_type == card_type,
            *_served_filter(["tactic"]),
        )
    )).all()
    cards = {c.step: c for c in of_type}
    due_ids = {c.id for c in of_type if c.due_at <= now}
    return await tactic_payload(db, tactic, card_type, cards, due_ids)
