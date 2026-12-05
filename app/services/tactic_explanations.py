"""
Tactic explanations written by Claude (specs/features/03-tactics/tactics-polish.md, E).

A third batch kind in the explanation worker, alongside the openings' and the endgames'
(modelled on endgame_explanations.py): each cycle collects an ended tactic batch, or else
submits up to MAX_PER_BATCH `missed` / `allowed` tactics whose explanation is missing, from
an older prompt version, or written for an older detector version. Same adapter
(ClaudeClient), same Batches API, same model setting. A refused or unusable answer gets one
direct retry; still unusable, the row is marked refused (texts NULL, model "refused") and
not asked again until the prompt or detector version moves. Tests use a fake; never the API.
"""
import json
import logging
from datetime import UTC, datetime
from typing import Any

import chess
from sqlalchemy import or_, select

from ..config import settings
from ..db import async_session
from ..models.db_models import AnalyzedGame, ExplanationBatch, Tactic
from .explanation_service import ClaudeClient, _eval, message_json

logger = logging.getLogger(__name__)

# Bump when the prompt or schema changes: rows written with an older version are rewritten.
TACTIC_PROMPT_VERSION = 1
KIND = "tactic"
# The most tactics in one batch (bounds the first deploy's cost; the rest go in later cycles)
MAX_PER_BATCH = 500
REFUSED = "refused"  # ai_model of a row Claude wouldn't explain (texts NULL)

# The labels the board shows (frontend/src/utils/tacticThemes.ts)
THEME_LABELS = {
    "hanging_piece": "Hanging piece",
    "fork": "Fork",
    "pin": "Pin",
    "skewer": "Skewer",
    "discovered_attack": "Discovered attack",
    "double_check": "Double check",
    "back_rank_mate": "Back-rank mate",
    "mate": "Mate",
    "promotion": "Promotion",
    "trapped_piece": "Trapped piece",
    "removing_defender": "Removing the defender",
    "deflection": "Deflection",
    "attraction": "Attraction",
    "clearance": "Clearance",
    "interference": "Interference",
    "intermezzo": "Intermezzo",
    "x_ray_attack": "X-ray attack",
    "quiet_move": "Quiet move",
}

TACTIC_SYSTEM_PROMPT = """\
You are a chess coach for club players (rated about 1200-1800). You are given one tactical \
moment from the player's own game: the position the player faced, the move they played, and \
the tactic around it. Either the player missed a winning tactic, or their move allowed the \
opponent one. The player has just solved this position as a puzzle.

Explain from the player's side, in plain words, in two short parts of at most 40 words each:
- best_move: why the puzzle's winning move works: the tactical idea and what it wins. When \
the player missed a tactic, that is the player's winning move; when the player allowed one, it \
is the opponent's winning move.
- your_move: what the move played in the game did instead. When the player missed a tactic: \
what that move did and what it let go. When the player allowed one: what it overlooked, and \
that the safer move given was fine.

The evaluations are there to ground you; don't quote engine numbers to the player. Don't \
mention named games or players. If the data doesn't support a clear point, say less rather \
than guess."""

TACTIC_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "best_move": {"type": "string"},
        "your_move": {"type": "string"},
    },
    "required": ["best_move", "your_move"],
    "additionalProperties": False,
}


def custom_id(t: Tactic) -> str:
    """tc-<id>-<detector_version>: a result for a row the detector has since rewritten
    isn't stored."""
    return f"tc-{t.id}-{t.detector_version}"


def theme_label(key: str) -> str:
    return THEME_LABELS.get(key) or key.replace("_", " ").capitalize()


def _line_san(board: chess.Board, line_json: str) -> str:
    """The line's plies in numbered SAN from `board`, as far as they stay legal."""
    try:
        plies = json.loads(line_json or "{}").get("plies", [])
    except (ValueError, AttributeError):
        plies = []
    replay = board.copy(stack=False)
    moves = []
    for ply in plies:
        try:
            move = chess.Move.from_uci(ply["uci"])
        except (ValueError, TypeError, KeyError):
            break
        if move not in replay.legal_moves:
            break
        moves.append(move)
        replay.push(move)
    return board.variation_san(moves) if moves else ""


def build_tactic_params(t: Tactic, game: AnalyzedGame | None, model: str) -> dict[str, Any]:
    """The Messages API parameters for one missed or allowed tactic (used in a batch)."""
    board = chess.Board(t.fen_before)
    if game is not None:
        color = game.user_color
    else:
        color = "white" if board.turn == chess.WHITE else "black"
    try:
        played_move = chess.Move.from_uci(t.played_uci)
        played = board.variation_san([played_move])
    except (ValueError, AssertionError):
        played_move, played = None, t.played_san
    lines = [
        f"The player has the {color} pieces.",
        f"Position before the player's move (FEN): {t.fen_before}",
        f"The player played: {played}",
    ]
    if t.outcome == "missed":
        lines.append(f"The player could have won with: {_line_san(board, t.line) or t.best_san}")
    else:
        after = board.copy(stack=False)
        if played_move is not None and played_move in after.legal_moves:
            after.push(played_move)
        lines.append("After the player's move the opponent can win with: "
                     f"{_line_san(after, t.line) or 'unknown'}")
    try:
        themes = [theme_label(k) for k in json.loads(t.themes or "[]")]
    except ValueError:
        themes = []
    lines.append(f"Themes: {', '.join(themes)}" if themes else "Themes: no clear theme")
    if t.outcome == "missed":
        lines.append(
            f"Stockfish, from the player's side: {_eval(t.eval_best_cp)} after the winning "
            f"move, {_eval(t.eval_played_cp)} after the move played."
        )
    else:
        lines.append(f"A safer move for the player was {t.best_san}.")
    return {
        "model": model,
        "max_tokens": 8000,
        "system": TACTIC_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": "\n".join(lines)}],
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": TACTIC_OUTPUT_SCHEMA},
        },
    }


def parse_tactic_explanation(message: Any) -> dict[str, str] | None:
    """{best_move, your_move} from a Message, or None if refused or unusable."""
    data = message_json(message)
    if data is None:
        return None
    best, yours = data.get("best_move"), data.get("your_move")
    if not (isinstance(best, str) and best.strip() and isinstance(yours, str) and yours.strip()):
        return None
    return {"best_move": best.strip(), "your_move": yours.strip()}


def _is_pending():
    """A missed or allowed tactic not explained (nor refused) at the current prompt version
    and its current detector version. A refused row has both versions set, so it's asked
    again only when one of them moves."""
    return (
        Tactic.outcome.in_(("missed", "allowed")),
        or_(Tactic.ai_version.is_(None),
            Tactic.ai_version < TACTIC_PROMPT_VERSION,
            Tactic.ai_detector_version.is_(None),
            Tactic.ai_detector_version != Tactic.detector_version),
    )


async def _pending(db) -> list[Tactic]:
    """The tactics to explain next: oldest first, at most MAX_PER_BATCH."""
    return list((await db.scalars(
        select(Tactic).where(*_is_pending()).order_by(Tactic.id).limit(MAX_PER_BATCH)
    )).all())


def _id_of(cid: str) -> int | None:
    try:
        return int(cid.split("-")[1])
    except (IndexError, ValueError):
        return None


async def _current(db, cid: str) -> Tactic | None:
    """The row as it is now in the database, if it still asks for `cid`'s answer. The
    detector may rewrite (a new version) or delete a row while a batch's results or a
    direct retry are awaited; then that answer is for the old tactic and isn't stored."""
    tactic_id = _id_of(cid)
    if tactic_id is None:
        return None
    row = await db.scalar(select(Tactic).where(Tactic.id == tactic_id)
                          .execution_options(populate_existing=True))
    return row if row is not None and custom_id(row) == cid else None


def _store(t: Tactic, parsed: dict[str, str], model: str, version: int) -> None:
    t.ai_best_move = parsed["best_move"]
    t.ai_your_move = parsed["your_move"]
    t.ai_model = model
    t.ai_version = version
    t.ai_detector_version = t.detector_version


async def run_tactic_cycle(claude: ClaudeClient | None) -> dict:
    """Collect ended tactic batches, then submit a new one if none is open and some
    tactic needs explaining. Only batches of kind "tactic" are looked at."""
    if claude is None:
        return {"skipped": "no API key"}
    summary = {"stored": 0, "retried": 0, "submitted": 0}
    async with async_session() as db:
        open_batches = (await db.scalars(
            select(ExplanationBatch).where(ExplanationBatch.status != "ended",
                                           ExplanationBatch.kind == KIND)
        )).all()
        still_open = False
        for batch in open_batches:
            status = await claude.batch_status(batch.batch_id)
            if status != "ended":
                batch.status = status
                still_open = True
                continue
            retry: list[tuple[str, Tactic]] = []
            for cid, result_type, message in await claude.batch_results(batch.batch_id):
                if result_type != "succeeded":
                    continue  # errored or expired: asked again next cycle
                t = await _current(db, cid)
                if t is None:
                    continue  # rewritten or removed meanwhile: asked again as it is now
                parsed = parse_tactic_explanation(message)
                if parsed is None:
                    retry.append((cid, t))
                    continue
                _store(t, parsed, batch.model, batch.prompt_version or TACTIC_PROMPT_VERSION)
                summary["stored"] += 1
            for cid, t in retry:
                summary["retried"] += 1
                game = await db.get(AnalyzedGame, t.game_id)
                try:
                    message = await claude.create_with_fallback(
                        build_tactic_params(t, game, batch.model))
                except Exception:
                    logger.exception(f"Direct tactic explanation failed: tactic {t.id}")
                    continue
                parsed = parse_tactic_explanation(message)
                t = await _current(db, cid)
                if t is None:
                    continue  # rewritten or removed during the retry
                if parsed is None:
                    # Marker: don't ask (and pay) again at these versions
                    logger.warning(f"Tactic explanation refused or unusable twice: {t.id}")
                    t.ai_best_move = t.ai_your_move = None
                    t.ai_model = REFUSED
                    t.ai_version = TACTIC_PROMPT_VERSION
                    t.ai_detector_version = t.detector_version
                    continue
                _store(t, parsed, batch.model, TACTIC_PROMPT_VERSION)
                summary["stored"] += 1
            batch.status = "ended"
            batch.ended_at = datetime.now(UTC).replace(tzinfo=None)
        await db.commit()

        if still_open:
            return summary
        rows = await _pending(db)
        if not rows:
            return summary
        games = {g.id: g for g in (await db.scalars(
            select(AnalyzedGame).where(AnalyzedGame.id.in_({t.game_id for t in rows}))
        )).all()}
        model = settings.EXPLANATION_MODEL
        requests = [{"custom_id": custom_id(t),
                     "params": build_tactic_params(t, games.get(t.game_id), model)}
                    for t in rows]
        batch_id = await claude.create_batch(requests)
        db.add(ExplanationBatch(batch_id=batch_id, model=model, status="in_progress",
                                prompt_version=TACTIC_PROMPT_VERSION, kind=KIND))
        await db.commit()
        summary["submitted"] = len(requests)
        logger.info(f"Tactic explanation batch {batch_id}: {len(requests)} tactics ({model})")
        return summary
