"""
Opening explanations written by Claude (specs/features/02-openings, D4;
R4.1, R4.2, R4.6).

For every accepted (position, move) that has no explanation yet, Blundr
asks Claude why the move makes sense, grounded in its own data: the moves so
far, the opening name, whether the move is theory, a Stockfish evaluation
and main line, and the replies the player's opponents have chosen. Answers
are stored once per (position, move) and shared by every player who has
that position.

All generation goes through the Message Batches API at half price, since
nobody waits on an explanation. One cycle (run_explanation_cycle) collects
ended batches, retries refused or unusable answers once as a direct call
with the server-side fallback (which the Batches API doesn't accept), and,
when no batch is open, submits the next batch. The background worker runs
a cycle every few minutes, and right away when positions are accepted.

Every call to the API goes through a small adapter (AnthropicClaude), so
tests use a fake and never reach the API.
"""
import asyncio
import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, Protocol

import anthropic
import chess
import chess.engine
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.exc import IntegrityError

from ..config import settings
from ..db import async_session
from ..models.db_models import (
    TRAINED,
    AnalyzedGame,
    ExplanationBatch,
    ExplanationRequest,
    OpeningExplanation,
    OpeningName,
    RepertoireMove,
    TheoryMove,
)
from ..models.schemas import ExplanationResponse
from .analysis_service import MATE_SCORE, _analysis_limit, _open_engine
from .engine_lines import cached_engine_lines
from .repertoire_service import TreeGame, build_tree, line_to, reachable

logger = logging.getLogger(__name__)

# Bump when the prompt or schema changes: the batch worker rewrites Claude's
# explanations written with an older version (see _pending). v4: why the move
# rather than the alternatives listed.
PROMPT_VERSION = 4

SYSTEM_PROMPT = """\
You explain chess opening moves to a club player (rated about 1200-1800) who is building an \
opening repertoire from their own games. You are given one position from their repertoire and \
the move they play there, with data about it: the moves so far, the opponent's last move, the \
opening name, whether the move is established theory, a Stockfish evaluation and main line, the \
other moves worth considering in the position, and the replies their opponents have chosen.

Write three short parts, each one or two plain sentences, about 60 words in all:
- their_move: why the opponent played their last move: the idea or threat behind it, and what \
they aim for next. Describe it by what it does in this position, without giving away the \
player's answer (it is shown before the player moves). An empty string when there is no \
opponent move yet.
- why_this_move: why the player's move answers it, and why it is chosen over the main \
alternatives listed (name one or two and what they do less well, or why they are fine too).
- plan: what the player aims for over the next few moves.

Base what you say on the data given. Don't mention named games or players. If the position is \
unusual or the data doesn't support a clear point, say less rather than guess."""

OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "their_move": {"type": "string"},
        "why_this_move": {"type": "string"},
        "plan": {"type": "string"},
    },
    "required": ["their_move", "why_this_move", "plan"],
    "additionalProperties": False,
}

FALLBACK_BETA = "server-side-fallback-2026-07-01"
PV_PLIES = 6         # engine main line shown to Claude
REPLIES_SHOWN = 5    # opponents' most common replies shown to Claude


# --- the request --------------------------------------------------------------

@dataclass
class ExplanationInput:
    """Everything Claude is told about one (position, move)."""
    position_key: str
    move_uci: str
    move_san: str
    color: str                               # the player's side
    line_san: list[str]                      # moves from the start to the position
    fen: str
    opening: tuple[str, str] | None          # (eco, name)
    theory_line: str | None                  # named line the move is on; None = off-book
    eval_before_cp: int | None = None        # player's side
    eval_after_cp: int | None = None         # player's side, after the move
    best_san: str | None = None
    pv_san: list[str] | None = None
    opponent_replies: list[tuple[str, int]] | None = None  # (san, games)
    # Other moves worth considering: (san, Stockfish eval for the player or None, theory line or None)
    alternatives: list[tuple[str, int | None, str | None]] | None = None


def custom_id_for(position_key: str, move_uci: str) -> str:
    """A batch custom_id for a (position, move): stable, and within the API's
    [a-zA-Z0-9_-]{1,64} rule (position keys contain '/' and spaces)."""
    return "x" + hashlib.sha1(f"{position_key}|{move_uci}".encode()).hexdigest()[:40]


def _numbered(sans: list[str]) -> str:
    parts = []
    for i, san in enumerate(sans):
        parts.append(f"{i // 2 + 1}. {san}" if i % 2 == 0 else san)
    return " ".join(parts) if parts else "(the starting position)"


def _eval(cp: int | None) -> str:
    if cp is None:
        return "unknown"
    if abs(cp) >= MATE_SCORE - 1000:
        return "a forced mate for " + ("the player" if cp > 0 else "the opponent")
    return f"{cp / 100:+.2f}"


def _last_move(sans: list[str]) -> str | None:
    """The last move of `sans` numbered on its own ("2...Nf6", "3. Bc4"), or None."""
    if not sans:
        return None
    i = len(sans) - 1
    return f"{i // 2 + 1}. {sans[i]}" if i % 2 == 0 else f"{i // 2 + 1}...{sans[i]}"


def build_params(item: ExplanationInput, model: str) -> dict[str, Any]:
    """The Messages API parameters for one explanation (used in a batch)."""
    last = _last_move(item.line_san)
    lines = [
        f"Opening: {item.opening[1]} ({item.opening[0]})" if item.opening else "Opening: unnamed",
        f"Moves so far: {_numbered(item.line_san)}",
        f"The opponent just played: {last}" if last else "No opponent move yet.",
        f"Position (FEN): {item.fen}",
        f"The player has the {item.color} pieces and plays: {item.move_san}",
        (f"This move is theory, on the named line: {item.theory_line}" if item.theory_line
         else "This move is not on any named opening line (off-book)."),
    ]
    if item.eval_before_cp is not None:
        lines.append(
            f"Stockfish, from the player's side: {_eval(item.eval_before_cp)} before the move, "
            f"{_eval(item.eval_after_cp)} after it."
        )
    if item.best_san:
        main = f"; its main line: {' '.join(item.pv_san)}" if item.pv_san else ""
        lines.append(f"Stockfish's best move here: {item.best_san}{main}")
    if item.alternatives:
        alts = "; ".join(
            san + "".join([f" (Stockfish {_eval(cp)})" if cp is not None else "",
                           f" (theory: {line})" if line else ""])
            for san, cp, line in item.alternatives
        )
        lines.append(f"Other moves here: {alts}")
    if item.opponent_replies:
        replies = ", ".join(
            f"{san} ({n} game{'s' if n != 1 else ''})" for san, n in item.opponent_replies
        )
        lines.append(f"Replies the player's opponents chose after {item.move_san}: {replies}")
    return {
        "model": model,
        "max_tokens": 8000,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": "\n".join(lines)}],
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
        },
    }


def message_json(message: Any) -> dict | None:
    """The JSON object a Message's text holds, or None if refused or not an object."""
    if getattr(message, "stop_reason", None) == "refusal":
        return None
    text = next((b.text for b in message.content if getattr(b, "type", None) == "text"), None)
    if text is None:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def parse_explanation(message: Any) -> dict[str, str | None] | None:
    """The explanation in a Message, or None if refused or unusable."""
    data = message_json(message)
    if data is None:
        return None
    theirs, why, plan = data.get("their_move"), data.get("why_this_move"), data.get("plan")
    if not (isinstance(plan, str) and plan.strip() and isinstance(why, str) and why.strip()):
        return None
    if theirs is not None and not isinstance(theirs, str):
        return None
    return {"their_move": (theirs or "").strip() or None, "why_this_move": why.strip(),
            "plan": plan.strip()}


# --- the API adapter ----------------------------------------------------------

class ClaudeClient(Protocol):
    async def create_batch(self, requests: list[dict]) -> str: ...
    async def batch_status(self, batch_id: str) -> str: ...
    async def batch_results(self, batch_id: str) -> list[tuple[str, str, Any]]: ...
    async def create_with_fallback(self, params: dict) -> Any: ...


class AnthropicClaude:
    """The real Claude API, through the anthropic SDK."""

    def __init__(self, api_key: str):
        self.client = anthropic.AsyncAnthropic(api_key=api_key)

    async def create_batch(self, requests: list[dict]) -> str:
        batch = await self.client.messages.batches.create(requests=requests)
        return batch.id

    async def batch_status(self, batch_id: str) -> str:
        return (await self.client.messages.batches.retrieve(batch_id)).processing_status

    async def batch_results(self, batch_id: str) -> list[tuple[str, str, Any]]:
        out = []
        async for entry in await self.client.messages.batches.results(batch_id):
            message = entry.result.message if entry.result.type == "succeeded" else None
            out.append((entry.custom_id, entry.result.type, message))
        return out

    async def create_with_fallback(self, params: dict) -> Any:
        return await self.client.beta.messages.create(
            **params, betas=[FALLBACK_BETA], fallbacks="default"
        )


# --- what needs explaining ----------------------------------------------------

async def _pending(db) -> list[tuple[str, str, str]]:
    """
    Accepted (position, move, san) to (re)write: no explanation, owner text or
    refusal marker yet, or only Claude's from an older PROMPT_VERSION (served
    as it is until its rewrite is stored). Owner text is never rewritten.
    Then the courses' requested moves with no explanation at all.
    """
    settled = exists().where(and_(
        OpeningExplanation.position_key == RepertoireMove.position_key,
        OpeningExplanation.move_uci == RepertoireMove.move_uci,
        or_(OpeningExplanation.source != "claude",
            OpeningExplanation.prompt_version >= PROMPT_VERSION),  # NULL version: old
    ))
    rows = (await db.execute(
        select(RepertoireMove.position_key, RepertoireMove.move_uci, RepertoireMove.move_san)
        .where(~settled, TRAINED)
        .distinct()
    )).all()
    out = [tuple(r) for r in rows]
    explained = exists().where(and_(
        OpeningExplanation.position_key == ExplanationRequest.position_key,
        OpeningExplanation.move_uci == ExplanationRequest.move_uci,
    ))
    requested = (await db.execute(
        select(ExplanationRequest.position_key, ExplanationRequest.move_uci,
               ExplanationRequest.move_san)
        .where(~explained).order_by(ExplanationRequest.id)
    )).all()
    seen = {(k, u) for k, u, _ in out}
    out += [tuple(r) for r in requested if (r[0], r[1]) not in seen]
    return out


async def load_book(db) -> tuple[dict, dict]:
    """(theory, names) from the opening book tables."""
    theory = {(k, u): line for k, u, line in (await db.execute(
        select(TheoryMove.position_key, TheoryMove.move_uci, TheoryMove.line_name))).all()}
    names = {k: (eco, name) for k, eco, name in (await db.execute(
        select(OpeningName.position_key, OpeningName.eco, OpeningName.name))).all()}
    return theory, names


async def build_input(
    key: str, uci: str, san: str, color: str,
    moves: dict[str, str], parents: dict[str, str | None], tree: dict,
    theory: dict, names: dict, engine,
) -> ExplanationInput | None:
    """
    The ExplanationInput for one (position, move) of a repertoire given as
    `moves` (position -> chosen move) with `parents` from reachable(), and
    the player's game `tree` for their opponents' replies. None when the
    repertoire doesn't reach the position. Shared by the batch job and the
    model benchmark.
    """
    line = line_to(key, moves, parents)
    if line is None:
        return None
    return await input_for_line(line, uci, san, color, tree, theory, names, engine)


async def input_for_line(
    line: list[str], uci: str, san: str, color: str,
    tree: dict, theory: dict, names: dict, engine,
) -> ExplanationInput:
    """The ExplanationInput for playing `uci` after `line` (uci moves from the
    start). `engine` (Stockfish, or None for no evaluations) grounds it, and
    the player's game `tree` (may be empty) gives their opponents' replies."""
    board = chess.Board()
    line_san = []
    opening = names.get(board.epd())
    for move_uci in line:
        move = chess.Move.from_uci(move_uci)
        line_san.append(board.san(move))
        board.push(move)
        opening = names.get(board.epd(), opening)

    key = board.epd()
    move = chess.Move.from_uci(uci)
    item = ExplanationInput(
        position_key=key, move_uci=uci, move_san=san, color=color, line_san=line_san,
        fen=board.fen(), opening=opening, theory_line=theory.get((key, uci)),
    )
    user_side = chess.WHITE if color == "white" else chess.BLACK
    limit = _analysis_limit()
    if engine is not None:
        info = await engine.analyse(board, limit)
        item.eval_before_cp = info["score"].pov(user_side).score(mate_score=MATE_SCORE)
        pv = list(info.get("pv") or [])[:PV_PLIES]
        if pv:
            item.best_san = board.san(pv[0])
            pv_board = board.copy()
            item.pv_san = []
            for pv_move in pv:
                item.pv_san.append(pv_board.san(pv_move))
                pv_board.push(pv_move)
    board.push(move)
    item.opening = names.get(board.epd(), opening)
    if engine is not None and not board.is_game_over():
        info = await engine.analyse(board, limit)
        item.eval_after_cp = info["score"].pov(user_side).score(mate_score=MATE_SCORE)
    child = tree.get(board.epd())
    if child is not None and child.moves:
        replies = sorted(child.moves.values(), key=lambda e: (-e.count, e.san))[:REPLIES_SHOWN]
        item.opponent_replies = [(e.san, e.count) for e in replies]
    return item


ALTERNATIVES_SHOWN = 4


async def alternatives(db, key: str, uci: str, theory: dict) -> list[tuple[str, int | None,
                                                                          str | None]]:
    """The other moves worth considering at `key`: Stockfish's cached top
    moves (eval for the side to move), then the named lines' other moves."""
    board = chess.Board(key + " 0 1")
    out: list[tuple[str, int | None, str | None]] = []
    seen = {uci}
    for move in await cached_engine_lines(db, key) or []:
        if move.uci not in seen:
            seen.add(move.uci)
            out.append((move.san, move.eval_cp, theory.get((key, move.uci))))
    for (k, u), line in theory.items():
        if k == key and u not in seen:
            seen.add(u)
            try:
                out.append((board.san(chess.Move.from_uci(u)), None, line))
            except ValueError:
                continue
    return out[:ALTERNATIVES_SHOWN]


async def load_user_games(db, user_id: int, color: str) -> list[TreeGame]:
    return [
        TreeGame(user_color=color, result=result, positions=json.loads(positions))
        for result, positions in (await db.execute(
            select(AnalyzedGame.result, AnalyzedGame.positions).where(
                AnalyzedGame.user_id == user_id, AnalyzedGame.user_color == color,
                AnalyzedGame.positions.is_not(None),
            ))).all()
    ]


async def _gather_inputs(db, items, engine) -> dict[tuple[str, str], ExplanationInput]:
    """Build ExplanationInputs for (position, move) items, from the first
    user who has each in their repertoire."""
    theory, names = await load_book(db)
    per_user: dict[tuple[int, str], tuple[dict, dict, dict]] = {}
    out: dict[tuple[str, str], ExplanationInput] = {}

    for key, uci, san in items:
        owner = (await db.execute(
            select(RepertoireMove.user_id, RepertoireMove.color)
            .where(RepertoireMove.position_key == key, RepertoireMove.move_uci == uci, TRAINED)
            .order_by(RepertoireMove.id).limit(1)
        )).first()
        if owner is None:
            # Not in a repertoire yet: a course's request, explained from its line
            req = await db.scalar(select(ExplanationRequest).where(
                ExplanationRequest.position_key == key, ExplanationRequest.move_uci == uci))
            if req is not None:
                out[(key, uci)] = await input_for_line(
                    req.line_uci.split(), uci, san, req.color, {}, theory, names, engine)
                out[(key, uci)].alternatives = await alternatives(db, key, uci, theory)
            continue
        user_id, color = owner
        if (user_id, color) not in per_user:
            moves = dict((await db.execute(
                select(RepertoireMove.position_key, RepertoireMove.move_uci)
                .where(RepertoireMove.user_id == user_id, RepertoireMove.color == color,
                       TRAINED)
            )).all())
            games = await load_user_games(db, user_id, color)
            per_user[(user_id, color)] = (moves, reachable(color, moves), build_tree(games, color))
        moves, parents, tree = per_user[(user_id, color)]
        item = await build_input(key, uci, san, color, moves, parents, tree, theory, names, engine)
        if item is not None:  # None: no longer reached; it'll be pruned
            item.alternatives = await alternatives(db, key, uci, theory)
            out[(key, uci)] = item
    return out


# --- one cycle ----------------------------------------------------------------

async def _store(db, key: str, uci: str, source: str, body: dict, model: str | None,
                 version: int = PROMPT_VERSION) -> None:
    """Add an explanation or marker, written with prompt `version`. Claude's
    replaces an older Claude row in place, so its id (and report_count)
    survive the rewrite."""
    if source == "claude":
        row = await db.scalar(select(OpeningExplanation).where(
            OpeningExplanation.position_key == key, OpeningExplanation.move_uci == uci,
            OpeningExplanation.source == "claude",
        ))
        if row is not None:
            row.body, row.model, row.prompt_version = json.dumps(body), model, version
            row.updated_at = datetime.now(UTC).replace(tzinfo=None)
            return
    db.add(OpeningExplanation(
        position_key=key, move_uci=uci, source=source, body=json.dumps(body),
        model=model, prompt_version=version if source == "claude" else None,
    ))


# --- explanations now, for a course (opening-course.md, "Getting explanations in time") ---

# Direct calls made per UTC day, across the app. In memory: a restart (a
# deploy) starts the count again, which is acceptable.
_direct_calls: dict[date, int] = {}


def _claim_direct_call() -> bool:
    """Count one direct call against today's cap; False when it's reached."""
    today = datetime.now(UTC).date()
    if today not in _direct_calls:
        _direct_calls.clear()
        _direct_calls[today] = 0
    if _direct_calls[today] >= settings.COURSE_EXPLANATIONS_PER_DAY:
        return False
    _direct_calls[today] += 1
    return True


# (position, move) with a direct call under way, and the detached tasks making
# them (referenced here so they aren't garbage-collected mid-call).
_in_flight: set[tuple[str, str]] = set()
_direct_tasks: set[asyncio.Task] = set()


async def explain_now(db, claude: ClaudeClient | None, color: str, line: list[str],
                      move_uci: str) -> bool:
    """
    Explain playing `move_uci` after `line` (uci from the start) with a direct
    call (full price) rather than waiting for a batch, and store it as an
    ordinary shared explanation. False, without calling the API, when there
    is no client, the move already has an explanation (or a refusal marker)
    or a call for it under way, or today's COURSE_EXPLANATIONS_PER_DAY is used
    up; False too when the call fails (the batch picks it up later) or the
    answer is refused or unusable (a refusal marker is stored, as the batch
    does, so it isn't paid for again). Grounded in the engine lines cached for the position,
    if any.

    The paid call and its store run as their own task with their own session:
    cancelling the caller (a newer prefetch job replacing it) doesn't lose an
    answer already paid for, and `db` is only read.
    """
    if claude is None:
        return False
    board = chess.Board()
    for uci in line:
        board.push_uci(uci)
    key = board.epd()
    if (key, move_uci) in _in_flight:
        return False
    if await db.scalar(select(OpeningExplanation.id).where(
        OpeningExplanation.position_key == key, OpeningExplanation.move_uci == move_uci,
    ).limit(1)) is not None:
        return False
    theory, names = await load_book(db)
    san = board.san(chess.Move.from_uci(move_uci))
    item = await input_for_line(line, move_uci, san, color, {}, theory, names, engine=None)
    item.alternatives = await alternatives(db, key, move_uci, theory)
    engine_moves = await cached_engine_lines(db, key)
    if engine_moves:
        item.eval_before_cp, item.best_san = engine_moves[0].eval_cp, engine_moves[0].san
        item.eval_after_cp = next((m.eval_cp for m in engine_moves if m.uci == move_uci), None)
    # Synchronous from here to create_task: no other caller can slip in between
    if (key, move_uci) in _in_flight or not _claim_direct_call():
        return False
    _in_flight.add((key, move_uci))
    model = settings.EXPLANATION_MODEL
    task = asyncio.create_task(_call_and_store(claude, key, move_uci, build_params(item, model),
                                               model))
    _direct_tasks.add(task)
    task.add_done_callback(_direct_tasks.discard)
    return await asyncio.shield(task)


async def finish_direct_calls(timeout_s: float = 5.0) -> int:
    """At shutdown: give the direct calls under way up to `timeout_s` to finish
    (they're paid for), then cancel the rest; the batch worker writes those
    explanations later. Returns how many were cancelled."""
    pending = list(_direct_tasks)
    if not pending:
        return 0
    _, still_running = await asyncio.wait(pending, timeout=timeout_s)
    for task in still_running:
        task.cancel()
    await asyncio.gather(*still_running, return_exceptions=True)
    if still_running:
        logger.info(f"Shutdown cancelled {len(still_running)} direct explanation call(s)")
    return len(still_running)


async def _call_and_store(claude: ClaudeClient, key: str, uci: str, params: dict,
                          model: str) -> bool:
    """The direct call for (key, uci) and its store, in a session of its own.
    Never raises: failures are logged and give False."""
    try:
        try:
            message = await claude.create_with_fallback(params)
        except Exception:
            logger.exception(f"Direct explanation failed: {key} {uci}")
            return False
        parsed = parse_explanation(message)
        if parsed is None:
            # Marker, as the batch stores: don't ask (and pay) again; the owner can still write one
            logger.warning(f"Direct explanation refused or unusable: {key} {uci}")
        async with async_session() as db:
            await _store(db, key, uci, "claude" if parsed else "refused", parsed or {}, model)
            try:
                await db.commit()
            except IntegrityError:  # explained meanwhile (a batch, or the owner)
                await db.rollback()
                return False
        return parsed is not None
    except Exception:
        logger.exception(f"Storing a direct explanation failed: {key} {uci}")
        return False
    finally:
        _in_flight.discard((key, uci))


_claude: AnthropicClaude | None = None


def claude_client() -> ClaudeClient | None:
    """The app's Claude client (shared by the batch worker and the course's
    direct calls), or None when ANTHROPIC_API_KEY is empty."""
    global _claude
    if not settings.ANTHROPIC_API_KEY:
        return None
    if _claude is None:
        _claude = AnthropicClaude(settings.ANTHROPIC_API_KEY)
    return _claude


async def run_explanation_cycle(claude: ClaudeClient | None, engine=None) -> dict:
    """
    Collect ended batches, then submit a new one if none is open and
    something needs explaining. `engine` is a Stockfish engine for the
    grounding evaluations; when None, one is opened for the cycle if needed.
    """
    if claude is None:
        return {"skipped": "no API key"}
    summary = {"stored": 0, "retried": 0, "submitted": 0}
    own_engine = None

    async def get_engine():
        nonlocal own_engine
        if engine is not None:
            return engine
        if own_engine is None:
            own_engine = await _open_engine()
        return own_engine

    try:
        async with async_session() as db:
            open_batches = (await db.scalars(
                select(ExplanationBatch).where(ExplanationBatch.status != "ended",
                                               ExplanationBatch.kind == "opening")
            )).all()
            still_open = False
            for batch in open_batches:
                status = await claude.batch_status(batch.batch_id)
                if status != "ended":
                    batch.status = status
                    still_open = True
                    continue
                pending = {custom_id_for(k, u): (k, u, s) for k, u, s in await _pending(db)}
                retry: list[tuple[str, str, str]] = []
                for custom_id, result_type, message in await claude.batch_results(batch.batch_id):
                    item = pending.pop(custom_id, None)
                    if item is None or result_type != "succeeded":
                        continue  # explained meanwhile, or errored/expired: asked again later
                    parsed = parse_explanation(message)
                    if parsed is None:
                        retry.append(item)
                    else:
                        # The prompt the batch was sent with: a batch in flight across a
                        # version bump is rewritten again (before v4 batches didn't record it)
                        await _store(db, item[0], item[1], "claude", parsed, batch.model,
                                     batch.prompt_version or 3)
                        summary["stored"] += 1
                if retry:
                    inputs = await _gather_inputs(db, retry, await get_engine())
                    for key, uci, _ in retry:
                        if (key, uci) not in inputs:
                            continue
                        summary["retried"] += 1
                        message = await claude.create_with_fallback(
                            build_params(inputs[(key, uci)], batch.model)
                        )
                        parsed = parse_explanation(message)
                        if parsed is not None:
                            await _store(db, key, uci, "claude", parsed, batch.model)
                            summary["stored"] += 1
                        else:
                            # Marker: don't ask (and pay) again; the owner can still write one.
                            logger.warning(f"Explanation refused or unusable twice: {key} {uci}")
                            await _store(db, key, uci, "refused", {}, batch.model)
                batch.status = "ended"
                batch.ended_at = datetime.now(UTC).replace(tzinfo=None)
            await db.commit()

            if still_open:
                return summary
            pending_items = await _pending(db)
            if not pending_items:
                return summary
            inputs = await _gather_inputs(db, pending_items, await get_engine())
            if not inputs:
                return summary
            model = settings.EXPLANATION_MODEL
            requests = [
                {"custom_id": custom_id_for(k, u), "params": build_params(item, model)}
                for (k, u), item in inputs.items()
            ]
            batch_id = await claude.create_batch(requests)
            db.add(ExplanationBatch(batch_id=batch_id, model=model, status="in_progress",
                                    prompt_version=PROMPT_VERSION, kind="opening"))
            await db.commit()
            summary["submitted"] = len(requests)
            logger.info(f"Explanation batch {batch_id}: {len(requests)} positions ({model})")
            return summary
    finally:
        if own_engine is not None:
            await own_engine.quit()


async def explanation_worker(kick: asyncio.Event) -> None:
    """
    Run a cycle every EXPLANATION_POLL_SECONDS, and soon after `kick` is set
    (positions accepted). Does nothing without an API key.
    """
    if not settings.ANTHROPIC_API_KEY:
        logger.info("No ANTHROPIC_API_KEY: opening explanations are off")
        return
    from .endgame_explanations import run_endgame_cycle  # they import this module
    from .tactic_explanations import run_tactic_cycle

    claude = claude_client()
    while True:
        # Openings, missed endgames (specs/features/04-endgames, D7), then tactics
        # (specs/features/03-tactics/tactics-polish.md, E): each its own batch kind, so
        # one failing or waiting never holds another back.
        for name, cycle in (("Explanation", lambda: run_explanation_cycle(claude)),
                            ("Endgame explanation", lambda: run_endgame_cycle(claude)),
                            ("Tactic explanation", lambda: run_tactic_cycle(claude))):
            try:
                summary = await cycle()
                if any(summary.values()):
                    logger.info(f"{name} cycle: {summary}")
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(f"{name} cycle failed; trying again next time")
        try:
            await asyncio.wait_for(kick.wait(), timeout=settings.EXPLANATION_POLL_SECONDS)
            await asyncio.sleep(30)  # let a run of acceptances land in one batch
        except TimeoutError:
            pass
        kick.clear()


# --- reading explanations -----------------------------------------------------

# Which explanation a player sees: the owner's own text first, then Claude's.
# "refused" rows are markers that stop resubmission, never shown.
SOURCE_PREFERENCE = ("owner", "claude")


def explanation_response(row: OpeningExplanation) -> ExplanationResponse:
    body = json.loads(row.body)
    return ExplanationResponse(
        id=row.id, position_key=row.position_key, move_uci=row.move_uci, source=row.source,
        their_move=body.get("their_move") or None, why_this_move=body.get("why_this_move", ""),
        plan=body.get("plan", ""), pawn_structure=body.get("pawn_structure") or None,
        model=row.model,
    )


async def preferred_explanation(db, position_key: str, move_uci: str) -> OpeningExplanation | None:
    """The explanation to show for (position, move), or None."""
    rows = (await db.scalars(
        select(OpeningExplanation).where(
            OpeningExplanation.position_key == position_key,
            OpeningExplanation.move_uci == move_uci,
            OpeningExplanation.source.in_(SOURCE_PREFERENCE),
        )
    )).all()
    by_source = {row.source: row for row in rows}
    return next((by_source[s] for s in SOURCE_PREFERENCE if s in by_source), None)


def _their_move(row: OpeningExplanation) -> str | None:
    try:
        text = json.loads(row.body).get("their_move")
    except (ValueError, AttributeError):
        return None
    return text.strip() or None if isinstance(text, str) else None


async def their_move_at(db, position_key: str, prefer_uci: str | None) -> str | None:
    """Why the opponent played the move that reached `position_key`: the
    `their_move` part of an explanation there, `prefer_uci`'s first (the
    user's reply), owner text before Claude's; None when none has one."""
    rows = (await db.scalars(
        select(OpeningExplanation).where(
            OpeningExplanation.position_key == position_key,
            OpeningExplanation.source.in_(SOURCE_PREFERENCE),
        )
    )).all()
    rank = {source: i for i, source in enumerate(SOURCE_PREFERENCE)}
    rows = sorted(rows, key=lambda r: (r.move_uci != prefer_uci, rank[r.source], r.id))
    return next((text for row in rows if (text := _their_move(row))), None)


async def request_explanations(db, color: str, items: list[tuple[list[str], str]]) -> int:
    """Queue (line, move) pairs (uci from the start, `color` to move) for the
    batch worker, skipping moves already explained (or refused) or queued.
    Commits; returns how many were added."""
    added = 0
    for line, uci in items:
        board = chess.Board()
        for move in line:
            board.push_uci(move)
        key = board.epd()
        done = await db.scalar(select(OpeningExplanation.id).where(
            OpeningExplanation.position_key == key, OpeningExplanation.move_uci == uci).limit(1))
        queued = await db.scalar(select(ExplanationRequest.id).where(
            ExplanationRequest.position_key == key, ExplanationRequest.move_uci == uci))
        if done is not None or queued is not None:
            continue
        db.add(ExplanationRequest(
            position_key=key, move_uci=uci, move_san=board.san(chess.Move.from_uci(uci)),
            color=color, line_uci=" ".join(line)))
        added += 1
    try:
        await db.commit()
    except IntegrityError:  # queued meanwhile by another course's job
        await db.rollback()
        return 0
    return added
