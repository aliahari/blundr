"""
Opening course routes (specs/features/02-openings/opening-course.md,
"Choosing an opening"): search the named lines, suggest openings from the
user's own games, list the user's courses, and start one ("Conflicts with
your repertoire": nothing in the repertoire changes without a yes).
"Stepping through a course" (the step endpoints) serves the course player one
move at a time.
"""
import asyncio
import json
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal

import chess
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..db import get_db
from ..models.db_models import AnalyzedGame, OpeningCourse, RepertoireMove, User
from ..models.schemas import (
    CandidateRow,
    CourseOut,
    CourseStep,
    CourseSummary,
    CourseVariations,
    CreateCourseRequest,
    DrillRunRequest,
    NamedLineOut,
    PlayCourseRequest,
    SuggestedFamily,
    VariationExit,
    VariationRow,
)
from ..services import (
    builder_prefetch,
    builder_service,
    course_service,
    course_variations,
    opening_catalog,
)
from ..services.course_walk import course_walk, variation_counts
from ..services.opening_catalog import NamedLine
from ..services.repertoire_builder import Walk, completion
from ..services.repertoire_service import build_tree, hidden_ancestors, reachable
from ..services.theory_line import load_out_of_theory_at
from .deps import get_current_user
from .repertoire import (
    ENGINE_WAIT_S,
    NEXT_BUDGET_S,
    _accepted_rows,
    _add_card,
    _candidates,
    _delete_cards,
    _depth,
    _kick_explanations,
    _load_book,
    _load_games,
    _master_moves,
    _masters_book,
    _prune,
    _recheck_in_background,
)

router = APIRouter(prefix="/courses", tags=["courses"])

Color = Literal["white", "black"]

SUGGESTED_LIMIT = 5
GAME_PLIES = 20  # a game's opening is the deepest named position in its first 20 plies
MAX_EVEN_DEPTH = 20  # course depths are even up to move 20; a longer spine keeps its length


def _line_out(line: NamedLine) -> NamedLineOut:
    return NamedLineOut(eco=line.eco, name=line.name, family=line.family, sans=line.sans)


async def _cached_walk(
    db: AsyncSession, request: Request, user: User, color: str, spine: list[str],
    entry: int, repertoire: dict[str, str], depth: int,
) -> Walk:
    """The course's walk from cached reply data only (never waits on Lichess)."""
    result, _ = await builder_service.next_gaps(
        db, http=request.app.state.oauth_http, masters=_masters_book(request), user=user,
        color=color, depth=depth, repertoire=repertoire, my_games={}, budget_s=0,
        make_walk=lambda replies: course_walk(color, spine, entry, repertoire, replies, depth),
    )
    return result


@router.get("/search", response_model=list[NamedLineOut])
async def search_lines(
    q: str = Query(""),
    user: User = Depends(get_current_user),
) -> list[NamedLineOut]:
    """Named lines whose name has every word of the query, at most 20."""
    return [_line_out(line) for line in opening_catalog.search(q, limit=20)]


@router.get("/suggested", response_model=list[SuggestedFamily])
async def suggested(
    request: Request,
    color: Color,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[SuggestedFamily]:
    """The openings the user's own games reached most, as a colour, leaving
    out families the user already has a course for in that colour."""
    _, names = await _load_book(db)
    started = {
        opening_catalog.family(name) for name in (await db.scalars(
            select(OpeningCourse.name).where(
                OpeningCourse.user_id == user.id, OpeningCourse.color == color,
            )
        )).all()
    }
    rows = (await db.scalars(
        select(AnalyzedGame.positions).where(
            AnalyzedGame.user_id == user.id, AnalyzedGame.user_color == color,
            AnalyzedGame.positions.is_not(None),
        )
    )).all()
    counts: Counter[str] = Counter()
    for positions in rows:
        board = chess.Board()
        deepest = None
        for move in json.loads(positions)[:GAME_PLIES]:
            board.push_uci(move["uci"])
            named = names.get(board.epd())
            if named is not None:
                deepest = opening_catalog.family(named[1])
        if deepest is not None and deepest not in started:
            counts[deepest] += 1

    catalogue = opening_catalog.load_catalog()
    repertoire = {r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, color)}
    depth = _depth(user, color)
    out: list[SuggestedFamily] = []
    for family, games in counts.most_common(SUGGESTED_LIMIT):
        own = [line for line in catalogue if line.name == family]
        members = own or [line for line in catalogue if line.family == family]
        if not members:
            continue
        line = min(members, key=lambda item: len(item.ucis))
        entry = opening_catalog.entry_ply(line, names)
        walked = await _cached_walk(db, request, user, color, line.ucis, entry, repertoire, depth)
        prepared = None
        if any(walked.replies.values()):
            prepared = completion(walked, line.ucis[:entry])
        out.append(SuggestedFamily(
            family=family, games=games,
            prepared=round(prepared, 3) if prepared is not None else None,
            line=_line_out(line),
        ))
    return out


@router.get("", response_model=list[CourseOut])
async def list_courses(
    request: Request,
    color: Color | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[CourseOut]:
    """The user's courses, most recent first, with how many variations are learned."""
    query = select(OpeningCourse).where(OpeningCourse.user_id == user.id)
    if color is not None:
        query = query.where(OpeningCourse.color == color)
    courses = (await db.scalars(
        query.order_by(OpeningCourse.created_at.desc(), OpeningCourse.id.desc())
    )).all()
    rows_by_color: dict[str, list[RepertoireMove]] = {}
    out: list[CourseOut] = []
    for course in courses:
        if course.color not in rows_by_color:
            rows_by_color[course.color] = await _accepted_rows(db, user.id, course.color)
        rows = rows_by_color[course.color]
        repertoire = {r.position_key: r.move_uci for r in rows}
        out.append(await _course_out(db, request, user, course, repertoire, rows))
    return out


def _course_depth(user: User, color: str, spine: list[str]) -> int:
    """The colour's depth, raised to at least the spine's last move number;
    even up to move 20."""
    depth = max(_depth(user, color), (len(spine) + 1) // 2)
    if depth <= MAX_EVEN_DEPTH and depth % 2:
        depth += 1
    return depth


def _catalogue_line(spine: list[str]) -> NamedLine:
    """The named line with exactly these moves, or a 400."""
    line = next((line for line in opening_catalog.load_catalog() if line.ucis == spine), None)
    if line is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That isn't one of the named lines")
    return line


def _spine_moves(spine: list[str]) -> list[tuple[str, chess.Move, str, bool]]:
    """(position key, move, SAN, White to move) for each spine move, or a 400 if one is illegal."""
    board = chess.Board()
    out = []
    for uci in spine:
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Not a move: {uci!r}") from None
        if move not in board.legal_moves:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{uci} isn't legal on that line")
        out.append((board.epd(), move, board.san(move), board.turn == chess.WHITE))
        board.push(move)
    return out


def _conflict(
    color: str, accepted: dict[str, str], key: str, yours_san: str, uci: str, san: str, ply: int,
) -> dict:
    """A 409's entry: the course's move against the repertoire's at `key`
    (`ply` moves from the start, for the move number), and how many
    repertoire moves replacing it would remove."""
    planned = dict(accepted)
    planned[key] = uci
    kept = reachable(color, planned)
    return {
        "position_key": key, "yours_san": yours_san, "course_san": san,
        "removed_below": sum(1 for k in accepted if k not in kept), "ply": ply,
    }


async def _find_course(
    db: AsyncSession, user_id: int, color: str, spine_uci: str
) -> OpeningCourse | None:
    return await db.scalar(select(OpeningCourse).where(
        OpeningCourse.user_id == user_id, OpeningCourse.color == color,
        OpeningCourse.spine_uci == spine_uci,
    ))


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _variations(course_id: int, color: str, rows: list[RepertoireMove]) -> list[list[RepertoireMove]]:
    """The course's variations: for each leaf of its moves (a course move with no
    course move below it), the course's moves from the start down to it."""
    parents = reachable(color, {r.position_key: r.move_uci for r in rows})
    by_key = {r.position_key: r for r in rows}
    chains: dict[str, list[RepertoireMove]] = {}
    for r in rows:
        if r.course_id != course_id or r.position_key not in parents:
            continue
        chain, node = [], r.position_key
        while node is not None:
            row = by_key[node]
            if row.course_id == course_id:
                chain.append(row)
            node = parents.get(node)
        chains[r.position_key] = chain[::-1]
    inner = {row.position_key for chain in chains.values() for row in chain[:-1]}
    return [chain for key, chain in chains.items() if key not in inner]


def _due_variations(course_id: int, color: str, rows: list[RepertoireMove]) -> int:
    now = _now()

    def due(row: RepertoireMove) -> bool:
        return any(c.last_reviewed_at is not None and c.due_at <= now for c in row.cards)

    return sum(1 for chain in _variations(course_id, color, rows) if any(map(due, chain)))


async def _course_out(
    db: AsyncSession, request: Request, user: User, course: OpeningCourse,
    repertoire: dict[str, str], rows: list[RepertoireMove] | None = None,
) -> CourseOut:
    walked = await _cached_walk(
        db, request, user, course.color, course.spine_uci.split(), course.entry_ply,
        repertoire, course.depth,
    )
    done, live_total = variation_counts(walked)
    total, complete = course_service.shown_total(course, live_total)
    if rows is None:
        rows = await _accepted_rows(db, user.id, course.color)
    entry = chess.Board()
    for uci in course.spine_uci.split()[:course.entry_ply]:
        entry.push_uci(uci)
    return CourseOut(
        id=course.id, entry_fen=entry.fen(), color=course.color, name=course.name, eco=course.eco,
        depth=course.depth, done=done, total=total, complete=complete, finished=course.finished_at is not None,
        drill=course_service.drill_out(course),
        due=_due_variations(course.id, course.color, rows),
    )


@router.post("", response_model=CourseOut)
async def create_course(
    body: CreateCourseRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseOut:
    """
    Start a course on a named line, or resume it if the user already has it.
    Where the line's own moves differ from the user's repertoire, a 409 lists
    the conflicts (and how many moves replacing each would remove) unless
    `replace` is set; then the line's moves replace them.
    """
    line = _catalogue_line(body.spine_uci)
    color = body.color
    spine = _spine_moves(line.ucis)
    rows = await _accepted_rows(db, user.id, color)
    by_key = {r.position_key: r for r in rows}
    accepted = {r.position_key: r.move_uci for r in rows}

    # User-turn spine positions where the repertoire holds a different move
    conflicts = [
        (ply, key, move, san) for ply, (key, move, san, white) in enumerate(spine)
        if white == (color == "white") and key in accepted and accepted[key] != move.uci()
    ]
    if conflicts and not body.replace:
        raise HTTPException(status.HTTP_409_CONFLICT, {"conflicts": [
            _conflict(color, accepted, key, by_key[key].move_san, move.uci(), san, ply)
            for ply, key, move, san in conflicts
        ]})

    spine_uci = " ".join(line.ucis)
    course = await _find_course(db, user.id, color, spine_uci)

    if conflicts:
        builder_prefetch.cancel_prefetch(request.app, user.id)
        for _ply, key, move, san in conflicts:
            row = by_key[key]
            await _delete_cards(db, row)
            row.move_uci, row.move_san, row.source = move.uci(), san, "course"
            await _add_card(db, row)  # not introduced: the course shows it, explained, first
        await _prune(db, rows, color)
        await db.commit()  # before the course row, so losing a race below keeps it
        # As after a builder pick: recheck the games, wake the explanations worker
        _recheck_in_background(request, user.id, color)
        _kick_explanations(request)

    if course is None:
        _, names = await _load_book(db)
        course = OpeningCourse(
            user_id=user.id, color=color, name=line.name, eco=line.eco, spine_uci=spine_uci,
            entry_ply=opening_catalog.entry_ply(line, names),
            depth=_course_depth(user, color, line.ucis),
        )
        db.add(course)
        try:
            await db.commit()
        except IntegrityError:
            # A simultaneous request created it first: resume that one
            await db.rollback()
            await db.refresh(user)  # the rollback expired it
            course = await _find_course(db, user.id, color, spine_uci)
            if course is None:
                raise
        await db.refresh(course)

    if conflicts:
        # The replaced moves are this course's now
        for _ply, key, _move, _san in conflicts:
            by_key[key].course_id = course.id
        await db.commit()

    # Every move the course will teach, explained ahead by the batch worker
    builder_prefetch.schedule_course_explanations(request.app, user.id, course.id)
    repertoire = {
        r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, color)
    }
    return await _course_out(db, request, user, course, repertoire)


# --- stepping through a course ------------------------------------------------

def _depth_cap(spine: list[str]) -> int:
    """The deepest a course goes: move 20, or the spine's last move if later."""
    return max(MAX_EVEN_DEPTH, (len(spine) + 1) // 2)


def _board_after(line: list[str]) -> chess.Board:
    """The board after `line` (uci from the start), or a 400 if it isn't legal."""
    board = chess.Board()
    for _, move, _, _ in _spine_moves(line):
        board.push(move)
    return board


async def _hidden_row(
    db: AsyncSession, user_id: int, color: str, key: str
) -> RepertoireMove | None:
    """The untrained repertoire row at `key` (no course taught it), if any."""
    return await db.scalar(
        select(RepertoireMove)
        .where(RepertoireMove.user_id == user_id, RepertoireMove.color == color,
               RepertoireMove.position_key == key, RepertoireMove.course_id.is_(None))
        .options(selectinload(RepertoireMove.cards))
    )


async def _own_course(db: AsyncSession, user: User, course_id: int) -> OpeningCourse:
    course = await db.get(OpeningCourse, course_id)
    if course is None or course.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such course")
    return course


def course_candidates_at(
    db: AsyncSession, http, book, user: User, color: str, *,
    level_budget: Callable[[], float], engine_wait: float,
) -> course_service.CandidatesAt:
    """The choices at a course's user turn (course_service.CandidatesAt), with
    the user's level data waited on up to `level_budget()` seconds and the
    engine up to `engine_wait` (0: only if it's free), and the user's own
    moves from their games as `color`. Shared by the step and the course's
    prefetch."""
    tree_cache: dict = {}

    async def candidates_at(board: chess.Board, key: str, chosen: str | None) -> list[CandidateRow]:
        theory, names = await _load_book(db)
        if "tree" not in tree_cache:  # once per step or prefetch run, not per position
            tree_cache["tree"] = build_tree(await _load_games(db, user.id, color), color,
                                            theory=theory)
        node = tree_cache["tree"].get(key)
        played = sorted(node.moves.values(), key=lambda e: (-e.count, e.san)) if node else []
        masters_here = (await _master_moves(book, [key])).get(key)
        level = await builder_service.level_moves(db, http, user, key, budget_s=level_budget())
        candidates, _ = await _candidates(
            db, board, key, played=played, masters_here=masters_here, theory=theory,
            available=book is not None, chosen=chosen, level=level, engine_wait=engine_wait,
            names=names, include_level=True,
        )
        return candidates
    return candidates_at


async def _step(
    db: AsyncSession, request: Request, user: User, course: OpeningCourse, line: list[str],
) -> CourseStep:
    """The course's step at `line`: the walk waits on the explorer up to the
    builder's budget, then falls back to master games."""
    color, spine = course.color, course.spine_uci.split()
    repertoire = {r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, color)}
    http, book = request.app.state.oauth_http, _masters_book(request)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + NEXT_BUDGET_S
    result, _ = await builder_service.next_gaps(
        db, http=http, masters=book, user=user, color=color, depth=course.depth,
        repertoire=repertoire, my_games={}, budget_s=NEXT_BUDGET_S,
        make_walk=lambda replies: course_walk(color, spine, course.entry_ply, repertoire,
                                              replies, course.depth),
    )

    drilled = course_service.drilled_line(course)
    if drilled is not None and drilled[:len(line)] != line:
        line = []  # as course_step: off the drilled line, the drill starts over
    try:
        step = await course_service.course_step(
            db, course=course, line=line, result=result, repertoire=repertoire,
            candidates_at=course_candidates_at(
                db, http, book, user, color, level_budget=lambda: max(0.0, deadline - loop.time()),
                engine_wait=ENGINE_WAIT_S),
        )
    except course_service.EngineBusy:
        await db.commit()  # finished_at follows the walk all the same
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "engine busy") from None
    step.out_of_theory_at = await load_out_of_theory_at(db, book, line)
    await db.commit()  # finished_at: set when the walk has no gaps, cleared when it has
    return step


MASTERED_DAYS = 6  # as the colour page: answered right on two separate days


@router.get("/{course_id}/summary", response_model=CourseSummary)
async def course_summary(
    course_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseSummary:
    """The course page's counts: variations to review, new ones to learn, and its
    moves learned and mastered. From cached reply data only."""
    course = await _own_course(db, user, course_id)
    rows = await _accepted_rows(db, user.id, course.color)
    walked = await _cached_walk(
        db, request, user, course.color, course.spine_uci.split(), course.entry_ply,
        {r.position_key: r.move_uci for r in rows}, course.depth,
    )
    done, live_total = variation_counts(walked)
    total, _ = course_service.shown_total(course, live_total)
    cards = [c for r in rows if r.course_id == course.id for c in r.cards
             if c.last_reviewed_at is not None]
    return CourseSummary(
        due_variations=_due_variations(course.id, course.color, rows),
        new_variations=max(0, total - done),
        learned_moves=len(cards),
        mastered_moves=sum(1 for c in cards if c.interval_days >= MASTERED_DAYS),
    )


def _san_at(positions: list[dict], ply: int, *ucis: str) -> list[str]:
    """The SANs of `ucis` as played from the position before `ply` of a game."""
    board = chess.Board()
    try:
        for entry in positions[:ply - 1]:
            board.push_uci(entry["uci"])
        return [board.san(chess.Move.from_uci(u)) for u in ucis]
    except (KeyError, TypeError, ValueError, AssertionError):
        return list(ucis)


@router.get("/{course_id}/variations", response_model=CourseVariations)
async def get_variations(
    course_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseVariations:
    """Each learned variation of the course with how often it came up in the
    user's games of its colour and the last time they left it
    (course-variations.md). Computed on read from stored games; no engine, no Lichess."""
    course = await _own_course(db, user, course_id)
    color, spine = course.color, course.spine_uci.split()
    rows = await _accepted_rows(db, user.id, color)
    repertoire = {r.position_key: r.move_uci for r in rows}
    by_key = {r.position_key: r for r in rows}
    parents = reachable(color, repertoire)
    chains = []
    for variation in _variations(course.id, color, rows):
        keys, node = [], variation[-1].position_key
        while node is not None:  # every row on the way, other courses' too
            keys.append(node)
            node = parents.get(node)
        chains.append(keys[::-1])
    board = chess.Board()
    for uci in spine[:course.entry_ply]:
        board.push_uci(uci)
    entry_key = board.epd()
    lines = course_variations.build_lines(color, repertoire, chains, course.entry_ply, spine)

    games = []
    for game_id, lichess_id, played_at, raw in (await db.execute(
        select(AnalyzedGame.id, AnalyzedGame.lichess_game_id, AnalyzedGame.played_at,
               AnalyzedGame.positions)
        .where(AnalyzedGame.user_id == user.id, AnalyzedGame.user_color == color,
               AnalyzedGame.positions.is_not(None))
    )).all():
        positions = json.loads(raw)
        reached, deviation = course_variations.replay(positions, color, repertoire)
        games.append(course_variations.GameResult(
            game_id, lichess_id, played_at, reached, deviation, positions))
    by_game = {g.game_id: g for g in games}
    header, stats = course_variations.variation_stats(lines, games, entry_key)

    def exit_out(e: course_variations.Exit | None) -> VariationExit | None:
        if e is None:
            return None
        played, expected = _san_at(by_game[e.game_id].positions, e.ply, e.played_uci,
                                   e.expected_uci)
        row = by_key.get(e.position_key)
        return VariationExit(
            played_at=e.played_at, lichess_url=f"https://lichess.org/{e.lichess_id}#{e.ply}",
            ply=e.ply, played_san=played, expected_san=expected,
            before_learned=row is not None and e.played_at < row.created_at)

    now = _now()
    due_keys = {chain[-1].position_key: any(
        c.last_reviewed_at is not None and c.due_at <= now for r in chain for c in r.cards)
        for chain in _variations(course.id, color, rows)}
    out = []
    for v, st in zip(lines, stats, strict=True):
        board = chess.Board()
        sans = []
        for uci in v.line:
            move = chess.Move.from_uci(uci)
            sans.append(board.san(move))
            board.push(move)
        out.append(VariationRow(
            moves=sans, branch_ply=v.branch_ply,
            opening=await course_service.opening_at(db, v.line),
            due=due_keys.get(v.leaf_key, False), met=st.met, completed=st.completed,
            exits=st.exits, last_exit=exit_out(st.last_exit)))
    shown = await _course_out(db, request, user, course, repertoire, rows)
    return CourseVariations(
        games=header.games, early_exits=header.early_exits,
        last_early_exit=exit_out(header.last_early_exit),
        to_learn=max(0, shown.total - shown.done), variations=out)


@router.get("/{course_id}/step", response_model=CourseStep)
async def get_step(
    course_id: int,
    request: Request,
    line: str = Query("", description="uci moves from the start, comma-separated"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseStep:
    """The course's next step from `line`: the user's move, the opponent's
    reply, or the end of the variation."""
    course = await _own_course(db, user, course_id)
    ucis = [u.strip() for u in line.split(",")] if line.strip() else []
    _board_after(ucis)
    step = await _step(db, request, user, course, ucis)
    if step.kind != "theirs":  # the client plays the reply and asks again at once
        builder_prefetch.schedule_course_prefetch(request.app, user.id, course.id, ucis)
    return step


@router.post("/{course_id}/play", response_model=CourseStep)
async def play_move(
    course_id: int,
    body: PlayCourseRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseStep:
    """
    Play the user's move at `line`: it becomes the repertoire move there
    (source "course", its card introduced) if it isn't already; if it is,
    its card is introduced if it hasn't been yet. A different
    repertoire move there is a 409 (as when starting a course) unless
    `replace`. Answers with the step after the move.
    """
    course = await _own_course(db, user, course_id)
    color, spine = course.color, course.spine_uci.split()
    board = _board_after(body.line)
    n = len(body.line)
    if (n % 2 == 0) != (color == "white"):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "It's the opponent's move there")
    try:
        move = chess.Move.from_uci(body.move_uci)
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Not a move: {body.move_uci!r}") from None
    if move not in board.legal_moves:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That move isn't legal there")
    uci, san, key = move.uci(), board.san(move), board.epd()
    if n < len(spine) and spine[:n] == body.line and uci != spine[n]:
        spine_san = board.san(chess.Move.from_uci(spine[n]))
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"This course plays {spine_san} here")
    drilled = course_service.drilled_line(course)
    if drilled is not None and drilled[:n] != body.line:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Finish replaying this variation first")

    rows = await _accepted_rows(db, user.id, color)
    accepted = {r.position_key: r.move_uci for r in rows}
    row = next((r for r in rows if r.position_key == key), None)
    if row is None or row.move_uci != uci:
        planned = dict(accepted)
        planned[key] = uci
        if key not in reachable(color, planned):
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                "Your repertoire doesn't reach that position yet")
        if row is not None and not body.replace:
            raise HTTPException(status.HTTP_409_CONFLICT, {"conflicts": [
                _conflict(color, accepted, key, row.move_san, uci, san, n)]})
        builder_prefetch.cancel_prefetch(request.app, user.id)
        if row is None:
            hidden = await _hidden_row(db, user.id, color, key)
            if hidden is not None:
                # A move no course taught (old builder, games) holds the position:
                # the course's move takes its place, with a card of its own
                row = hidden
                await _delete_cards(db, row)
                row.move_uci, row.move_san, row.source = uci, san, "course"
                row.course_id = course.id
            else:
                row = RepertoireMove(
                    user_id=user.id, color=color, position_key=key, move_uci=uci,
                    move_san=san, source="course", course_id=course.id,
                    cards=[],  # loaded (empty), so no async lazy load
                )
                db.add(row)
            rows.append(row)
        else:
            # A different move to learn: the old card's history doesn't apply
            await _delete_cards(db, row)
            row.move_uci, row.move_san, row.source = uci, san, "course"
            row.course_id = course.id
        await _add_card(db, row)
        course_service.introduce(row.cards[0], await course_service.first_due_day(user.id, db))
        course_service.start_drill_pending(course)
        await _prune(db, rows, color)
        await db.commit()
        # As after a builder pick: recheck the games, wake the explanations worker
        _recheck_in_background(request, user.id, color)
        _kick_explanations(request)
    elif row.cards and row.cards[0].last_reviewed_at is None:
        # Already the repertoire move (say, replaced at course start) but not yet shown
        if row.course_id is None:
            row.course_id = course.id
        course_service.introduce(row.cards[0], await course_service.first_due_day(user.id, db))
        course_service.start_drill_pending(course)
        await db.commit()
    after = [*body.line, uci]
    step = await _step(db, request, user, course, after)
    builder_prefetch.schedule_course_prefetch(request.app, user.id, course.id, after)
    return step


@router.post("/{course_id}/drill", response_model=CourseStep)
async def drill_run(
    course_id: int,
    body: DrillRunRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseStep:
    """
    Report a run of the drilled variation: `clean` (no wrong move, as the
    client saw it) adds to the clean runs in a row, else resets them; two in a
    row end the drill. Grades no card. Answers with the step from the start:
    the drill's again, or the next variation's.
    """
    course = await _own_course(db, user, course_id)
    if course_service.drilled_line(course) != body.line:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That isn't the variation being replayed")
    course_service.record_drill_run(course, body.clean)
    await db.commit()
    step = await _step(db, request, user, course, [])
    builder_prefetch.schedule_course_prefetch(request.app, user.id, course.id, [])
    return step


@router.post("/{course_id}/deeper", response_model=CourseOut)
async def go_deeper(
    course_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CourseOut:
    """Raise the course's depth by two moves (up to move 20, or the spine's
    length if longer); the course carries on with the new variations."""
    course = await _own_course(db, user, course_id)
    cap = _depth_cap(course.spine_uci.split())
    if course.depth >= cap:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"This course already goes up to move {cap}")
    course.depth = min(course.depth + 2, cap)
    course.finished_at = None
    course.planned_variations, course.planned_complete = None, 0  # mapped again
    await db.commit()
    builder_prefetch.schedule_course_explanations(request.app, user.id, course.id)  # new moves
    repertoire = {
        r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, course.color)
    }
    return await _course_out(db, request, user, course, repertoire)


@router.delete("/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_course(
    course_id: int,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """
    Delete a course with the moves it taught, their cards and review history.
    A move another course's moves lie below (a shared start belongs to the
    oldest course) moves to that course instead, so no course is cut off.
    """
    course = await _own_course(db, user, course_id)
    color = course.color
    builder_prefetch.cancel_prefetch(request.app, user.id)
    rows = await _accepted_rows(db, user.id, color)
    moves = {r.position_key: r.move_uci for r in rows}
    course_ids = {r.position_key: (None if r.course_id == course.id else r.course_id)
                  for r in rows}
    kept = hidden_ancestors(color, moves, course_ids)
    remaining = []
    for row in rows:
        if row.course_id != course.id:
            remaining.append(row)
        elif row.position_key in kept:
            row.course_id = kept[row.position_key]
            remaining.append(row)
        else:
            await _delete_cards(db, row)
            await db.delete(row)
    await _prune(db, remaining, color)
    await db.delete(course)
    await db.commit()
    _recheck_in_background(request, user.id, color)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
