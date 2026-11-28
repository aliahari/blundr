"""
Opening course routes (specs/features/02-openings/opening-course.md,
"Choosing an opening"): search the named lines, suggest openings from the
user's own games, list the user's courses, and start one ("Conflicts with
your repertoire": nothing in the repertoire changes without a yes).
"""
import json
from collections import Counter
from typing import Literal

import chess
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..models.db_models import AnalyzedGame, OpeningCourse, User
from ..models.schemas import CourseOut, CreateCourseRequest, NamedLineOut, SuggestedFamily
from ..services import builder_prefetch, builder_service, course_service, opening_catalog
from ..services.course_walk import course_walk, variation_counts
from ..services.opening_catalog import NamedLine
from ..services.repertoire_builder import Walk, completion
from ..services.repertoire_service import reachable
from .deps import get_current_user
from .repertoire import (
    _accepted_rows,
    _add_card,
    _delete_cards,
    _depth,
    _kick_explanations,
    _load_book,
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
    """The openings the user's own games reached most, as a colour."""
    _, names = await _load_book(db)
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
        if deepest is not None:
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
    repertoires: dict[str, dict[str, str]] = {}
    out: list[CourseOut] = []
    for course in courses:
        if course.color not in repertoires:
            repertoires[course.color] = {
                r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, course.color)
            }
        out.append(await _course_out(db, request, user, course, repertoires[course.color]))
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


async def _find_course(
    db: AsyncSession, user_id: int, color: str, spine_uci: str
) -> OpeningCourse | None:
    return await db.scalar(select(OpeningCourse).where(
        OpeningCourse.user_id == user_id, OpeningCourse.color == color,
        OpeningCourse.spine_uci == spine_uci,
    ))


async def _course_out(
    db: AsyncSession, request: Request, user: User, course: OpeningCourse,
    repertoire: dict[str, str],
) -> CourseOut:
    walked = await _cached_walk(
        db, request, user, course.color, course.spine_uci.split(), course.entry_ply,
        repertoire, course.depth,
    )
    done, total = variation_counts(walked)
    return CourseOut(
        id=course.id, color=course.color, name=course.name, eco=course.eco,
        depth=course.depth, done=done, total=total, finished=course.finished_at is not None,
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
        (key, move, san) for key, move, san, white in spine
        if white == (color == "white") and key in accepted and accepted[key] != move.uci()
    ]
    if conflicts and not body.replace:
        detail = []
        for key, move, san in conflicts:
            planned = dict(accepted)
            planned[key] = move.uci()
            kept = reachable(color, planned)
            detail.append({
                "position_key": key, "yours_san": by_key[key].move_san, "course_san": san,
                "removed_below": sum(1 for k in accepted if k not in kept),
            })
        raise HTTPException(status.HTTP_409_CONFLICT, {"conflicts": detail})

    spine_uci = " ".join(line.ucis)
    course = await _find_course(db, user.id, color, spine_uci)

    if conflicts:
        builder_prefetch.cancel_prefetch(request.app, user.id)
        for key, move, san in conflicts:
            row = by_key[key]
            await _delete_cards(db, row)
            row.move_uci, row.move_san, row.source = move.uci(), san, "course"
            await _add_card(db, row)
            due = await course_service.first_due_day(user.id, db)
            course_service.introduce(row.cards[0], due)
            await db.flush()  # the next first_due_day counts this card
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

    repertoire = {
        r.position_key: r.move_uci for r in await _accepted_rows(db, user.id, color)
    }
    return await _course_out(db, request, user, course, repertoire)
