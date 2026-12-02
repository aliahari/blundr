"""
Repertoire routes (specs/features/02-openings, design D3; R2, R3, R5.1, R5.3).

The repertoire is stored in repertoire_moves, one row per position where it's
the user's turn, each with an `opening` review card. Only the moves a course
taught are trained (`TRAINED`, specs/features/app-structure/course-openings.md);
the old step-by-step builder's routes are gone. After a course changes the
repertoire it is re-walked from the start (repertoire_service.reachable): a
position the repertoire no longer leads to is removed with its card, and
every surviving position gets the parent of the first line that reaches it.
"""
import asyncio
import json
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Literal

import chess
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..db import async_session, get_db
from ..models.db_models import (
    TRAINED,
    AnalyzedGame,
    OpeningName,
    RepertoireDeviation,
    RepertoireMove,
    ReviewCard,
    ReviewLog,
    TheoryMove,
    User,
    new_review_card,
)
from ..models.schemas import (
    CandidateRow,
    DeviationResponse,
    GraphEdgeOut,
    GraphNodeOut,
    OpeningLabel,
    PanelRepertoireMove,
    PositionPanelResponse,
    RepertoireGraphResponse,
    RepertoireSummary,
    ReplyRow,
)
from ..services import builder_service
from ..services.deviation_service import recheck_games
from ..services.engine_lines import get_engine_lines
from ..services.explorer_service import ExplorerMove
from ..services.masters_service import MasterMove, MastersBook, is_theory
from ..services.repertoire_builder import DEFAULT_DEPTH, completion
from ..services.repertoire_graph import build_graph
from ..services.repertoire_service import (
    START_KEY,
    WORSE_WINPROB,
    Node,
    TreeGame,
    build_tree,
    reachable,
)
from .deps import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/repertoire", tags=["repertoire"])

Color = Literal["white", "black"]


# --- loading ----------------------------------------------------------------

async def _load_book(db: AsyncSession) -> tuple[dict, dict]:
    theory = {
        (key, uci): line
        for key, uci, line in (await db.execute(
            select(TheoryMove.position_key, TheoryMove.move_uci, TheoryMove.line_name)
        )).all()
    }
    names = {
        key: (eco, name)
        for key, eco, name in (await db.execute(
            select(OpeningName.position_key, OpeningName.eco, OpeningName.name)
        )).all()
    }
    return theory, names


async def _load_games(db: AsyncSession, user_id: int, color: str) -> list[TreeGame]:
    rows = (await db.execute(
        select(AnalyzedGame.result, AnalyzedGame.positions, AnalyzedGame.initial_eval_cp)
        .where(
            AnalyzedGame.user_id == user_id,
            AnalyzedGame.user_color == color,
            AnalyzedGame.positions.is_not(None),
        )
    )).all()
    return [
        TreeGame(user_color=color, result=result, positions=json.loads(positions),
                 initial_eval_cp=initial)
        for result, positions, initial in rows
    ]


async def _accepted_rows(db: AsyncSession, user_id: int, color: str) -> list[RepertoireMove]:
    """The colour's trained repertoire: the moves courses taught. Moves from the
    old builder or accepted from games stay in the table, hidden."""
    return list((await db.scalars(
        select(RepertoireMove)
        .where(RepertoireMove.user_id == user_id, RepertoireMove.color == color, TRAINED)
        .options(selectinload(RepertoireMove.cards))
        .order_by(RepertoireMove.id)
    )).all())


# --- positions --------------------------------------------------------------

def _san(key: str, uci: str) -> str:
    board = chess.Board()
    board.set_epd(key)
    return board.san(chess.Move.from_uci(uci))


def _opening(key: str, names: dict, inherited: tuple[str, str] | None = None):
    label = names.get(key, inherited)
    return OpeningLabel(eco=label[0], name=label[1]) if label else None


# --- changing the repertoire ------------------------------------------------

async def _delete_cards(db: AsyncSession, row: RepertoireMove) -> None:
    """Remove a position's cards and their review history."""
    card_ids = [card.id for card in row.cards]
    if card_ids:
        await db.execute(delete(ReviewLog).where(ReviewLog.card_id.in_(card_ids)))
    for card in list(row.cards):
        await db.delete(card)
    row.cards.clear()


async def _add_card(db: AsyncSession, row: RepertoireMove) -> None:
    await db.flush()  # the row needs its id first
    card = new_review_card(
        user_id=row.user_id, kind="opening", card_type="play", repertoire_move_id=row.id
    )
    db.add(card)
    await db.flush()  # one at a time, so card ids follow line order
    row.cards.append(card)


async def _prune(db: AsyncSession, rows: list[RepertoireMove], color: str) -> int:
    """Remove positions the repertoire no longer reaches; refresh parent keys."""
    parents = reachable(color, {r.position_key: r.move_uci for r in rows})
    removed = 0
    for row in rows:
        if row.position_key in parents:
            row.parent_key = parents[row.position_key]
        else:
            await _delete_cards(db, row)
            await db.delete(row)
            removed += 1
    return removed


def _kick_explanations(request: Request) -> None:
    """New positions may need explanations: wake the background worker."""
    kick = getattr(request.app.state, "explanation_kick", None)
    if kick is not None:
        kick.set()


# --- routes -----------------------------------------------------------------
# /deviations is declared before /{color}, so "deviations" isn't taken for a colour.

@router.get("/deviations", response_model=list[DeviationResponse])
async def list_deviations(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[DeviationResponse]:
    """Where recent games left the user's repertoire, newest first (R6.4)."""
    rows = (await db.execute(
        select(RepertoireDeviation, AnalyzedGame.lichess_game_id, AnalyzedGame.played_at)
        .join(AnalyzedGame, AnalyzedGame.id == RepertoireDeviation.game_id)
        .where(RepertoireDeviation.user_id == user.id)
        .order_by(AnalyzedGame.played_at.desc())
        .limit(50)
    )).all()
    return [
        DeviationResponse(
            game_id=d.game_id, lichess_game_id=lichess_id, played_at=played_at.isoformat(),
            ply=d.ply, side=d.side, position_key=d.position_key, expected_uci=d.expected_uci,
            played_uci=d.played_uci, punish_uci=d.punish_uci,
            played_was_theory=d.played_was_theory,
        )
        for d, lichess_id, played_at in rows
    ]


# --- the repertoire graph (specs/features/02-openings/repertoire-graph.md) ---

def _masters_book(request: Request) -> MastersBook | None:
    book = getattr(request.app.state, "masters_book", None)
    return book if book is not None and book.available else None


async def _master_moves(book: MastersBook | None, keys) -> dict[str, list[MasterMove]]:
    if book is None:
        return {}
    return await asyncio.to_thread(book.moves, list(keys))


def _theory_source(book: MastersBook | None) -> str:
    return "masters" if book is not None else "dataset"


def _games_reaching(tree: Mapping[str, Node], key: str) -> int:
    if key == START_KEY:
        root = tree.get(START_KEY)
        return sum(e.count for e in root.moves.values()) if root else 0
    return sum(e.count for n in tree.values() for e in n.moves.values() if e.child_key == key)


def _master_score(m: MasterMove, white_to_move: bool) -> float:
    wins = m.white if white_to_move else m.black
    return (wins + 0.5 * m.draws) / m.games if m.games else 0.0


def _parse_line(line: str) -> tuple[chess.Board, list[str], list[str]]:
    """The board after a comma-separated uci line, the ucis, and their SANs; 400 if illegal."""
    board = chess.Board()
    ucis = [u.strip() for u in line.split(",")] if line.strip() else []
    sans = []
    for uci in ucis:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Not a move: {uci!r}") from None
        if move not in board.legal_moves:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Illegal move: {uci}")
        sans.append(board.san(move))
        board.push(move)
    return board, ucis, sans


def _pick_blocked_at(ucis: list[str], color: str, repertoire: Mapping[str, str]) -> list[str] | None:
    """The line to the first user position on `ucis` whose repertoire move is
    missing or different, or None when the repertoire reaches the end of it."""
    board = chess.Board()
    for i, uci in enumerate(ucis):
        if (board.turn == chess.WHITE) == (color == "white"):
            if repertoire.get(board.epd()) != uci:
                return ucis[:i]
        board.push(chess.Move.from_uci(uci))
    return None


async def _user_deviation_keys(db: AsyncSession, user_id: int, color: str,
                               repertoire: Mapping[str, str]) -> set[str]:
    """Positions where the user played against a repertoire move that's still current."""
    rows = (await db.execute(
        select(RepertoireDeviation.position_key, RepertoireDeviation.expected_uci)
        .join(AnalyzedGame, AnalyzedGame.id == RepertoireDeviation.game_id)
        .where(RepertoireDeviation.user_id == user_id, RepertoireDeviation.side == "user",
               AnalyzedGame.user_color == color)
    )).all()
    return {key for key, expected in rows if repertoire.get(key) == expected}


async def _candidates(
    db: AsyncSession,
    board: chess.Board,
    key: str,
    *,
    played: list,
    masters_here: list[MasterMove] | None,
    theory: dict,
    available: bool,
    chosen: str | None,
    level: list[ExplorerMove] | None = None,
    engine_wait: float | None = None,
    engine: list | None | object = ...,
    names: dict | None = None,
    include_level: bool = False,
) -> tuple[list[CandidateRow], bool]:
    """The choices at the user's turn: the engine's top moves, master theory,
    the user's own moves and their repertoire move, with each one's numbers.
    The bool says the engine was busy."""
    white_to_move = board.turn == chess.WHITE
    if engine is ...:  # not run by the caller already
        engine = await (get_engine_lines(db, key) if engine_wait is None
                        else get_engine_lines(db, key, wait=engine_wait))
    ranks = {m.uci: (i + 1, m.eval_cp) for i, m in enumerate(engine or [])}
    master_by_uci = {m.uci: m for m in masters_here or ()}
    total_master = sum(m.games for m in masters_here or ())
    level_by_uci = {m.uci: m for m in level or ()}
    total_level = sum(m.games for m in level or ())
    mine = {e.uci: e for e in played}
    total_mine = sum(e.count for e in played)

    def theory_of(uci: str) -> bool:
        return is_theory(key, uci, masters_here, theory, available)

    ucis_here = list(ranks)
    ucis_here += [m.uci for m in masters_here or () if theory_of(m.uci)]
    ucis_here += list(mine)
    if include_level and total_level:
        # What players at the user's level play, down to 1% of games
        ucis_here += [m.uci for m in level or () if m.games / total_level >= 0.01]
    if chosen:
        ucis_here.append(chosen)
    candidates = []
    for uci in dict.fromkeys(ucis_here):
        m, e, lv = master_by_uci.get(uci), mine.get(uci), level_by_uci.get(uci)
        rank, cp = ranks.get(uci, (None, None))
        level_wins = (lv.white if white_to_move else lv.black) if lv else 0
        level_losses = (lv.black if white_to_move else lv.white) if lv else 0
        child_name = None
        if names is not None:
            board.push(chess.Move.from_uci(uci))
            child_name = names.get(board.epd())
            board.pop()
        candidates.append(CandidateRow(
            uci=uci, san=board.san(chess.Move.from_uci(uci)), engine_rank=rank, eval_cp=cp,
            master_games=m.games if m else 0,
            master_share=round((m.games if m else 0) / total_master, 3) if total_master else None,
            master_score=round(_master_score(m, white_to_move), 3) if m else None,
            games=e.count if e else 0,
            share=round((e.count if e else 0) / total_mine, 3) if total_mine else None,
            score=round(e.score, 3) if e else None,
            theory=theory_of(uci),
            level_share=round((lv.games if lv else 0) / total_level, 3) if total_level else None,
            level_score=round((level_wins + 0.5 * lv.draws) / lv.games, 3)
            if lv and lv.games else None,
            level_games=lv.games if lv else 0,
            level_win=round(level_wins / lv.games, 3) if lv and lv.games else None,
            level_draw=round(lv.draws / lv.games, 3) if lv and lv.games else None,
            level_loss=round(level_losses / lv.games, 3) if lv and lv.games else None,
            opening=OpeningLabel(eco=child_name[0], name=child_name[1]) if child_name else None,
        ))
    candidates.sort(key=lambda c: (c.engine_rank is None, c.engine_rank or 0,
                                   -c.master_games, -c.games, c.san))
    return candidates, engine is None


# --- shared with courses ------------------------------------------------------

NEXT_BUDGET_S = 3.0  # the most a step waits on the Lichess explorer
ENGINE_WAIT_S = 1.0  # the most a step waits for the engine to be free


def _depth(user: User, color: str) -> int:
    return (user.depth_white if color == "white" else user.depth_black) or DEFAULT_DEPTH


def _recheck_in_background(request: Request, user_id: int, color: str) -> None:
    async def run() -> None:
        try:
            async with async_session() as db:
                await recheck_games(db, user_id, color)
                await db.commit()
        except Exception:
            logger.exception(f"Repertoire recheck failed for user {user_id} ({color})")

    tasks = getattr(request.app.state, "recheck_tasks", None)
    if tasks is None:
        tasks = request.app.state.recheck_tasks = set()
    task = asyncio.create_task(run())
    tasks.add(task)
    task.add_done_callback(tasks.discard)


MASTERED_DAYS = 6  # SM-2's second interval: answered right on two separate days


@router.get("/{color}/summary", response_model=RepertoireSummary)
async def get_summary(
    color: Color,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RepertoireSummary:
    """A colour's page: % complete at the depth (from cached data only, so it
    never waits on Lichess), positions saved, % of the opening cards mastered,
    and how many are due."""
    rows = await _accepted_rows(db, user.id, color)
    repertoire = {r.position_key: r.move_uci for r in rows}
    walked, _ = await builder_service.next_gaps(
        db, http=request.app.state.oauth_http, masters=_masters_book(request), user=user,
        color=color, depth=_depth(user, color), repertoire=repertoire, my_games={}, budget_s=0,
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    colour_cards = (
        select(ReviewCard)
        .join(RepertoireMove, RepertoireMove.id == ReviewCard.repertoire_move_id)
        .where(ReviewCard.user_id == user.id, ReviewCard.kind == "opening",
               RepertoireMove.color == color, TRAINED)
        .subquery()
    )
    # case() so SQLAlchemy reads the sums as numbers, not as booleans
    is_mastered = case(((colour_cards.c.last_reviewed_at.is_not(None))
                        & (colour_cards.c.interval_days >= MASTERED_DAYS), 1), else_=0)
    reviewed = colour_cards.c.last_reviewed_at.is_not(None)
    is_due = case((reviewed & (colour_cards.c.due_at <= now), 1), else_=0)
    is_new = case((~reviewed, 1), else_=0)
    cards, mastered, due, new = (await db.execute(select(
        func.count(), func.coalesce(func.sum(is_mastered), 0), func.coalesce(func.sum(is_due), 0),
        func.coalesce(func.sum(is_new), 0),
    ).select_from(colour_cards))).one()
    done = completion(walked, [])
    return RepertoireSummary(
        completion=round(done, 3) if done is not None else None,
        depth=_depth(user, color), saved=len(rows), cards=cards, mastered=mastered,
        mastered_pct=round(mastered / cards, 3) if cards else None, due=due, new=new,
    )


@router.get("/{color}/graph", response_model=RepertoireGraphResponse)
async def get_graph(
    color: Color,
    request: Request,
    unfold: list[str] = Query(default_factory=list),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RepertoireGraphResponse:
    """The user's lines for one colour, merged with their trained repertoire (course
    moves) and theory, folded."""
    theory, names = await _load_book(db)
    tree = build_tree(await _load_games(db, user.id, color), color, theory=theory)
    repertoire = {r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, color)}
    book = _masters_book(request)
    masters = await _master_moves(book, set(tree) | set(repertoire))
    deviations = await _user_deviation_keys(db, user.id, color, repertoire)
    graph = build_graph(tree, color, repertoire, masters, theory, names, deviations,
                        book is not None, frozenset(unfold))

    plies = (await db.scalars(
        select(AnalyzedGame.repertoire_plies).where(
            AnalyzedGame.user_id == user.id, AnalyzedGame.user_color == color,
            AnalyzedGame.repertoire_plies.is_not(None),
        )
    )).all()
    return RepertoireGraphResponse(
        nodes=[
            GraphNodeOut(
                key=n.key, user_to_move=n.user_to_move, games=n.games, ply=n.ply,
                parent=n.parent,
                opening=OpeningLabel(eco=n.opening[0], name=n.opening[1]) if n.opening else None,
                mark=n.mark, folded=n.folded,
            )
            for n in graph.nodes.values()
        ],
        edges=[GraphEdgeOut(**e.__dict__) for e in graph.edges],
        todo=graph.todo,
        theory_source=_theory_source(book),
        avg_moves_in_repertoire=round(sum(plies) / len(plies) / 2, 1) if plies else None,
        empty_repertoire=not repertoire,
    )


@router.get("/{color}/position", response_model=PositionPanelResponse)
async def get_position_panel(
    color: Color,
    request: Request,
    line: str = Query("", description="Moves from the start, uci, comma-separated"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> PositionPanelResponse:
    """Everything the panel shows for one position (the graph's selected node)."""
    board, ucis, sans = _parse_line(line)
    key = board.epd()
    user_to_move = (board.turn == chess.WHITE) == (color == "white")
    theory, names = await _load_book(db)
    tree = build_tree(await _load_games(db, user.id, color), color, theory=theory)
    repertoire = {r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, color)}
    book = _masters_book(request)
    masters_here = (await _master_moves(book, [key])).get(key)
    master_by_uci = {m.uci: m for m in masters_here or ()}
    total_master = sum(m.games for m in masters_here or ())
    available = book is not None
    node = tree.get(key)
    played = sorted(node.moves.values(), key=lambda e: (-e.count, e.san)) if node else []

    def theory_of(uci: str) -> bool:
        return is_theory(key, uci, masters_here, theory, available)

    def san(uci: str) -> str:
        return board.san(chess.Move.from_uci(uci))

    # The opening name, inherited along the line
    opening = names.get(START_KEY)
    walk = chess.Board()
    for uci in ucis:
        walk.push(chess.Move.from_uci(uci))
        opening = names.get(walk.epd(), opening)

    repertoire_move = None
    candidates: list[CandidateRow] = []
    replies: list[ReplyRow] = []
    answered_pct = None
    engine_busy = False
    note = None
    if user_to_move:
        chosen = repertoire.get(key)
        if chosen:
            # Explanations are read in Learn, not here (repertoire-builder.md)
            repertoire_move = PanelRepertoireMove(uci=chosen, san=san(chosen))
        candidates, engine_busy = await _candidates(
            db, board, key, played=played, masters_here=masters_here, theory=theory,
            available=available, chosen=chosen,
        )
        if played:
            usual = max(played, key=lambda e: (e.count, e.score, e.uci))
            if not theory_of(usual.uci):
                note = f"You usually play {usual.san} here, which is off-book."
            elif usual.avg_drop is not None and usual.avg_drop >= WORSE_WINPROB:
                others = [(n, u) for u, n in usual.best_ucis.items() if u != usual.uci]
                if others:
                    note = (f"You usually play {usual.san} here; "
                            f"{san(max(others)[1])} is clearly better.")
    else:
        total = sum(e.count for e in played)
        answered = 0
        for e in played:
            answer = repertoire.get(e.child_key)
            if answer:
                answered += e.count
            m = master_by_uci.get(e.uci)
            replies.append(ReplyRow(
                uci=e.uci, san=e.san, games=e.count,
                share=round(e.count / total, 3) if total else 0.0,
                score=round(e.score, 3),
                master_share=round(m.games / total_master, 3) if m and total_master else
                (0.0 if total_master else None),
                theory=theory_of(e.uci),
                answer_san=_san(e.child_key, answer) if answer else None,
                in_games=True,
            ))
        met = {e.uci for e in played}
        for m in masters_here or ():
            if m.uci in met or not theory_of(m.uci):
                continue
            board.push(chess.Move.from_uci(m.uci))
            child = board.epd()
            board.pop()
            answer = repertoire.get(child)
            replies.append(ReplyRow(
                uci=m.uci, san=san(m.uci), games=0, share=0.0, score=None,
                master_share=round(m.games / total_master, 3) if total_master else None,
                theory=True, answer_san=_san(child, answer) if answer else None,
                in_games=False,
            ))
        answered_pct = round(100 * answered / total, 1) if total else None

    return PositionPanelResponse(
        key=key, fen=board.fen(), line_san=sans, user_to_move=user_to_move,
        opening=OpeningLabel(eco=opening[0], name=opening[1]) if opening else None,
        games=_games_reaching(tree, key),
        repertoire_move=repertoire_move, candidates=candidates, replies=replies,
        answered_pct=answered_pct,
        pick_blocked_at=_pick_blocked_at(ucis, color, repertoire),
        theory_source=_theory_source(book), engine_busy=engine_busy, usual_move_note=note,
    )
