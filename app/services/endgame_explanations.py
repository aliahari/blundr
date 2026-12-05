"""
Missed-endgame explanations written by Claude (specs/features/04-endgames, D7).

A second batch kind in the explanation worker, alongside the openings': each
cycle collects an ended endgame batch, or else submits every `Endgame` row
whose explanation is missing or older than ENDGAME_PROMPT_VERSION. Same
adapter (ClaudeClient), same Batches API, same model setting. A refused or
unusable answer gets one direct retry; still unusable, the row is marked
refused (explanation NULL, model "refused") and not asked again until the
prompt version changes or the detector changes the row. Tests use a fake; never the API.
"""
import json
import logging
from datetime import UTC, datetime
from typing import Any

import chess
from sqlalchemy import or_, select

from ..config import settings
from ..db import async_session
from ..models.db_models import Endgame, ExplanationBatch
from .endgame_outcome import ENDING_LABELS
from .explanation_service import ClaudeClient, _eval, message_json

logger = logging.getLogger(__name__)

# Bump when the prompt or schema changes: rows written with an older version are rewritten.
ENDGAME_PROMPT_VERSION = 1
KIND = "endgame"

ENDGAME_SYSTEM_PROMPT = """\
You are a chess coach for club players (rated about 1200-1800). You are given one position from \
an endgame in the player's own game, where they were winning (or holding a draw) and the move \
they played let that result go. You get the position, the type of ending, the move played and \
what it changed, the better move with the line that follows it, and how the game really ended.

Explain from the player's side, in plain words, in two short parts of at most 50 words each:
- what_went_wrong: what the played move gave away, in this position.
- the_idea: the idea behind the better move. Name the endgame principle where one applies \
(the opposition, cutting off the king, the rook behind the passed pawn, the square of the pawn, \
activating the king, ...).

The evaluations are there to ground you; don't quote engine numbers or tablebase terms to the \
player. Don't mention named games or players. If the data doesn't support a clear point, say \
less rather than guess."""

ENDGAME_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "what_went_wrong": {"type": "string"},
        "the_idea": {"type": "string"},
    },
    "required": ["what_went_wrong", "the_idea"],
    "additionalProperties": False,
}

_RESULT_WORDS = {"win": "a win", "draw": "a draw", "loss": "a loss"}


REFUSED = "refused"  # explanation_model of a row Claude wouldn't explain (explanation NULL)


def custom_id(eg: Endgame) -> str:
    """eg-<id>-<ply>-<best_uci>: a result for a row the detector has since changed
    (another move) no longer matches, so it isn't stored. At most ~40 chars, [a-z0-9-]."""
    return f"eg-{eg.id}-{eg.ply}-{eg.best_uci}"


def _better_line(board: chess.Board, best_uci: str, line_json: str) -> str:
    """The better move and its line in numbered SAN; as far as the moves stay legal."""
    try:
        ucis = [best_uci, *json.loads(line_json or "[]")]
    except ValueError:
        ucis = [best_uci]
    replay = board.copy(stack=False)
    moves = []
    for uci in ucis:
        try:
            move = chess.Move.from_uci(uci)
        except (ValueError, TypeError):
            break
        if move not in replay.legal_moves:
            break
        moves.append(move)
        replay.push(move)
    return board.variation_san(moves) if moves else best_uci


def build_endgame_params(eg: Endgame, model: str) -> dict[str, Any]:
    """The Messages API parameters for one missed endgame (used in a batch)."""
    board = chess.Board(eg.fen_start)
    color = "white" if board.turn == chess.WHITE else "black"
    try:
        played = board.variation_san([chess.Move.from_uci(eg.played_uci)])
    except (ValueError, AssertionError):
        played = eg.played_san
    goal = "win" if eg.target == "win" else "hold the draw"
    lines = [
        f"Ending: {ENDING_LABELS.get(eg.ending_type, eg.ending_type)}",
        f"Position before the player's move (FEN): {eg.fen_start}",
        f"The player has the {color} pieces and should {goal} from here.",
        f"The player played: {played}",
    ]
    if eg.tb_before is not None or eg.tb_after is not None:
        lines.append(
            f"Tablebase, from the player's side: {eg.tb_before or 'unknown'} before the move, "
            f"{eg.tb_after or 'unknown'} after it."
        )
    if eg.eval_before_cp is not None or eg.eval_after_cp is not None:
        lines.append(
            f"Stockfish, from the player's side: {_eval(eg.eval_before_cp)} before the move, "
            f"{_eval(eg.eval_after_cp)} after it."
        )
    lines += [
        f"The better move, with the line that follows: {_better_line(board, eg.best_uci, eg.line)}",
        f"Expected result before the move: {_RESULT_WORDS.get(eg.target, eg.target)}. "
        f"The game really ended in {_RESULT_WORDS.get(eg.actual, eg.actual)} for the player.",
    ]
    return {
        "model": model,
        "max_tokens": 8000,
        "system": ENDGAME_SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": "\n".join(lines)}],
        "output_config": {
            "effort": "medium",
            "format": {"type": "json_schema", "schema": ENDGAME_OUTPUT_SCHEMA},
        },
    }


def parse_endgame_explanation(message: Any) -> dict[str, str] | None:
    """{what_went_wrong, the_idea} from a Message, or None if refused or unusable."""
    data = message_json(message)
    if data is None:
        return None
    wrong, idea = data.get("what_went_wrong"), data.get("the_idea")
    if not (isinstance(wrong, str) and wrong.strip() and isinstance(idea, str) and idea.strip()):
        return None
    return {"what_went_wrong": wrong.strip(), "the_idea": idea.strip()}


def _is_pending():
    """Not explained (nor refused) at the current prompt version. A refused row has
    explanation NULL with the current version, so it's not asked again; the detector
    clears all three fields when the item changes, so a changed row is."""
    return or_(Endgame.explanation_version.is_(None),
               Endgame.explanation_version < ENDGAME_PROMPT_VERSION)


async def _current(db, eg: Endgame, cid: str) -> Endgame | None:
    """The row as it is now in the database, if it still asks for `cid`'s answer. The
    detector may change (another move) or delete a row while a batch's results or a
    direct retry are awaited; then that answer is for the old move and isn't stored."""
    row = await db.scalar(select(Endgame).where(Endgame.id == eg.id)
                          .execution_options(populate_existing=True))
    return row if row is not None and custom_id(row) == cid else None


def _store(eg: Endgame, parsed: dict[str, str], model: str, version: int) -> None:
    eg.explanation = json.dumps(parsed)
    eg.explanation_model = model
    eg.explanation_version = version


async def run_endgame_cycle(claude: ClaudeClient | None) -> dict:
    """Collect ended endgame batches, then submit a new one if none is open and some
    endgame needs explaining. Only batches of kind "endgame" are looked at."""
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
            pending = {custom_id(eg): eg
                       for eg in (await db.scalars(select(Endgame).where(_is_pending()))).all()}
            retry: list[tuple[str, Endgame]] = []
            for cid, result_type, message in await claude.batch_results(batch.batch_id):
                eg = pending.pop(cid, None)
                if eg is None or result_type != "succeeded":
                    # explained, changed or removed meanwhile, or errored/expired: asked again
                    continue
                parsed = parse_endgame_explanation(message)
                if parsed is None:
                    retry.append((cid, eg))
                    continue
                eg = await _current(db, eg, cid)
                if eg is None:
                    continue  # changed or removed while the results were fetched
                _store(eg, parsed, batch.model, batch.prompt_version or ENDGAME_PROMPT_VERSION)
                summary["stored"] += 1
            for cid, eg in retry:
                summary["retried"] += 1
                try:
                    message = await claude.create_with_fallback(
                        build_endgame_params(eg, batch.model))
                except Exception:
                    logger.exception(f"Direct endgame explanation failed: endgame {eg.id}")
                    continue
                parsed = parse_endgame_explanation(message)
                eg = await _current(db, eg, cid)
                if eg is None:
                    continue  # changed or removed during the retry: asked again as it is now
                if parsed is None:
                    # Marker, as openings: don't ask (and pay) again at this prompt version
                    logger.warning(f"Endgame explanation refused or unusable twice: {eg.id}")
                    eg.explanation = None
                    eg.explanation_model = REFUSED
                    eg.explanation_version = ENDGAME_PROMPT_VERSION
                    continue
                _store(eg, parsed, batch.model, ENDGAME_PROMPT_VERSION)
                summary["stored"] += 1
            batch.status = "ended"
            batch.ended_at = datetime.now(UTC).replace(tzinfo=None)
        await db.commit()

        if still_open:
            return summary
        rows = (await db.scalars(select(Endgame).where(_is_pending()).order_by(Endgame.id))).all()
        if not rows:
            return summary
        model = settings.EXPLANATION_MODEL
        requests = [{"custom_id": custom_id(eg), "params": build_endgame_params(eg, model)}
                    for eg in rows]
        batch_id = await claude.create_batch(requests)
        db.add(ExplanationBatch(batch_id=batch_id, model=model, status="in_progress",
                                prompt_version=ENDGAME_PROMPT_VERSION, kind=KIND))
        await db.commit()
        summary["submitted"] = len(requests)
        logger.info(f"Endgame explanation batch {batch_id}: {len(requests)} endgames ({model})")
        return summary
