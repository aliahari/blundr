"""Tactics: finding the moments in a game worth a closer look, and keeping them.

``find_candidates()`` is pure, over the per-ply data stored on ``AnalyzedGame.positions``
(specs/features/03-tactics/design.md, D2). ``process_game()`` runs the whole pipeline for one
game: candidates, the engine's check (D3, ``tactics_engine``), the ``tactics`` rows and their
cards (D1), and the move of that game's old blunder cards onto them (D6).
"""

import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import chess
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.db_models import (
    AnalyzedGame,
    Blunder,
    ReviewCard,
    ReviewLog,
    Tactic,
    new_review_card,
)

if TYPE_CHECKING:
    from app.services.tactics_engine import TacticFinding

logger = logging.getLogger(__name__)

# Bump when the detection rules change: games checked with an older version are checked
# again by the backfill, their rows updated in place (D5).
DETECTOR_VERSION = 2  # 2: material bar 1 pawn, forks whose forker is taken and won back

MATE_CP = 10000
_MATE_THRESHOLD = 9000
_CLAMP_CP = 1000
_FOUND_MAX_GAP_CP = 50


@dataclass(frozen=True)
class Candidate:
    ply: int  # the user's move, 1-based
    kind: Literal["gap", "found"]
    eval_best_cp: int  # clamped E(p-1)
    eval_played_cp: int  # clamped E(p)


def clamp_cp(cp: int) -> int:
    """Clamp to ±1000 cp; a mate score (|cp| >= 9000) is kept as ±10000."""
    if abs(cp) >= _MATE_THRESHOLD:
        return MATE_CP if cp > 0 else -MATE_CP
    return max(-_CLAMP_CP, min(_CLAMP_CP, cp))


def _diff(a: int, b: int) -> int:
    """a - b on clamped values; two mate scores of the same sign are equal."""
    if abs(a) == MATE_CP and a == b:
        return 0
    return a - b


def _target(uci: str | None) -> str | None:
    return uci[2:4] if uci and len(uci) >= 4 else None


def find_candidates(
    positions: list[dict], user_color: str, initial_eval_cp: int | None
) -> list[Candidate]:
    """Plies where the user's move cost >= TACTICS_GAP_CP vs best play ("gap"), or
    where the opponent just handed over >= TACTICS_GAP_CP and the user took it ("found").
    """
    evals: list[int | None] = [None if initial_eval_cp is None else clamp_cp(initial_eval_cp)]
    for pos in positions:
        cp = pos.get("eval_cp")
        evals.append(None if cp is None else clamp_cp(cp))

    first_user_ply = 1 if user_color == "white" else 2
    gap_min = settings.TACTICS_GAP_CP
    out: list[Candidate] = []
    prev_miss_target: str | None = None  # best_uci target of the user's previous move, if a miss

    for p in range(first_user_ply, len(positions) + 1, 2):
        before, after = evals[p - 1], evals[p]
        miss_target: str | None = None
        if before is not None and after is not None:
            gap = _diff(before, after)
            if before > settings.TACTICS_LOST_FLOOR_CP:
                if gap >= gap_min:
                    miss_target = _target(positions[p - 1].get("best_uci"))
                    repeat = miss_target is not None and miss_target == prev_miss_target
                    if not repeat:
                        out.append(Candidate(p, "gap", before, after))
                elif gap < _FOUND_MAX_GAP_CP and p >= 2:
                    handed = evals[p - 2]
                    if handed is not None and _diff(before, handed) >= gap_min:
                        out.append(Candidate(p, "found", before, after))
        prev_miss_target = miss_target
    return out


# --- Persistence (D1, D5, D6) -----------------------------------------------------------


def _winner_steps(line: dict) -> int:
    """How many of the line's plies are the trainee's: one card per step."""
    return sum(1 for p in line.get("plies", []) if p.get("accepted") is not None)


def _line_json(finding: "TacticFinding") -> str:
    return json.dumps({
        "winner": finding.winner,
        "plies": [{"uci": p.uci, "san": p.san, "accepted": p.accepted} for p in finding.plies],
    })


async def _findings(
    engine, positions: list[dict], user_color: str, initial_eval_cp: int | None
) -> list[tuple[Candidate, chess.Board, "TacticFinding"]]:
    """Each candidate's findings, with the board the user faced (carrying the game's moves)."""
    # Imported here: tactics_engine imports this module.
    from app.services import tactics_engine

    color = chess.WHITE if user_color == "white" else chess.BLACK
    out = []
    board = chess.Board()
    replayed = 0
    for cand in find_candidates(positions, user_color, initial_eval_cp):
        while replayed < cand.ply - 1:
            board.push_uci(positions[replayed]["uci"])
            replayed += 1
        pos = positions[cand.ply - 1]
        findings = await tactics_engine.check_candidate(
            engine, board.copy(), pos["uci"], pos.get("best_uci"), cand, color
        )
        out.extend((cand, board.copy(), f) for f in findings)
    return out


def _tactic_values(
    positions: list[dict], cand: Candidate, board: chess.Board, finding: "TacticFinding"
) -> dict | None:
    """A finding's column values, or None when its best move can't be named."""
    pos = positions[cand.ply - 1]
    if finding.outcome == "allowed":
        # The engine's best where the user went wrong: the game analysis's, else the first
        # move the avoid card accepts.
        best_uci = pos.get("best_uci") or next(iter(finding.avoid_moves or []), None)
        try:
            best_san = board.san(chess.Move.from_uci(best_uci)) if best_uci else None
        except (ValueError, AssertionError):
            best_san = None
        if best_san is None:
            logger.warning(f"Tactic at ply {cand.ply}: no best move to name, skipped")
            return None
    else:
        best_uci, best_san = finding.plies[0].uci, finding.plies[0].san
    return {
        "fen_before": board.fen(),
        "played_uci": pos["uci"],
        "played_san": pos["san"],
        "best_uci": best_uci,
        "best_san": best_san,
        "eval_best_cp": cand.eval_best_cp,
        "eval_played_cp": cand.eval_played_cp,
        "line": _line_json(finding),
        "avoid_moves": None if finding.avoid_moves is None else json.dumps(finding.avoid_moves),
        "themes": json.dumps(finding.themes),
        "explanation": finding.explanation,
        "detector_version": DETECTOR_VERSION,
    }


def _tactic_from_blunder(game: AnalyzedGame, b: Blunder) -> Tactic:
    """An old Blunder the new rules don't flag, kept as a no-theme "allowed" tactic so its
    cards keep their history (D6): the opponent's refutation line, each of their moves the
    only one accepted, and the blunder's best move for the avoid card."""
    if b.refutation_line:
        refutation = [(p["move_uci"], p["move_san"]) for p in json.loads(b.refutation_line)]
    elif b.refutation_uci:
        refutation = [(b.refutation_uci, b.refutation_san or b.refutation_uci)]
    else:
        refutation = []  # the move ended the game: only the avoid card exists
    plies = [
        {"uci": uci, "san": san, "accepted": [uci] if i % 2 == 0 else None}
        for i, (uci, san) in enumerate(refutation)
    ]
    return Tactic(
        user_id=game.user_id, game_id=game.id, ply=b.ply, outcome="allowed",
        fen_before=b.fen_before, played_uci=b.move_played_uci, played_san=b.move_played_san,
        best_uci=b.best_move_uci, best_san=b.best_move_san,
        eval_best_cp=clamp_cp(b.eval_before_cp), eval_played_cp=clamp_cp(b.eval_after_cp),
        line=json.dumps({"winner": "opponent", "plies": plies}),
        avoid_moves=json.dumps([b.best_move_uci]), themes="[]",
        explanation=f"Best was {b.best_move_san}", blunder_id=b.id,
        detector_version=DETECTOR_VERSION,
    )


async def _has_history(db: AsyncSession, card: ReviewCard) -> bool:
    if card.last_reviewed_at is not None:
        return True
    return bool(await db.scalar(select(exists().where(ReviewLog.card_id == card.id))))


async def _repoint(db: AsyncSession, card: ReviewCard, tactic: Tactic, card_type: str) -> bool:
    """Re-file a blunder card onto a tactic, in place: same row, SM-2 state and ReviewLog
    rows untouched. If the target slot is already taken (a previous partial run), the card
    with review history keeps it: a never-reviewed occupant is removed, a reviewed one stays
    and the blunder card is left as it is (unserved, history intact)."""
    taken = await db.scalar(select(ReviewCard).where(
        ReviewCard.tactic_id == tactic.id, ReviewCard.card_type == card_type, ReviewCard.step == 0
    ))
    if taken is not None and taken.id != card.id:
        if await _has_history(db, taken):
            logger.warning(
                f"Card {card.id}: tactic {tactic.id} {card_type} 0 already has reviewed card "
                f"{taken.id}; leaving the blunder card as it is"
            )
            return False
        await db.delete(taken)
        await db.flush()  # free the slot before the update (the unique index)
    card.kind = "tactic"
    card.tactic_id = tactic.id
    card.blunder_id = None
    card.card_type = card_type
    card.step = 0
    await db.flush()
    return True


async def _migrate_blunder_cards(
    db: AsyncSession, game: AnalyzedGame, rows: dict[tuple[int, str], Tactic]
) -> list[Tactic]:
    """Move the game's blunder cards onto its tactics (D6). Returns the tactics created for
    blunders the new rules don't flag."""
    blunders = (await db.scalars(
        select(Blunder).where(Blunder.game_id == game.id).order_by(Blunder.ply)
    )).all()
    if not blunders:
        return []
    cards = (await db.scalars(
        select(ReviewCard)
        .where(ReviewCard.kind == "blunder", ReviewCard.blunder_id.in_([b.id for b in blunders]))
        .order_by(ReviewCard.id)
    )).all()
    by_blunder: dict[int, list[ReviewCard]] = {}
    for card in cards:
        by_blunder.setdefault(card.blunder_id, []).append(card)

    created = []
    for b in blunders:
        if b.id not in by_blunder:
            continue
        missed, allowed = rows.get((b.ply, "missed")), rows.get((b.ply, "allowed"))
        if missed is None and allowed is None:
            allowed = _tactic_from_blunder(game, b)
            db.add(allowed)
            await db.flush()
            rows[(b.ply, "allowed")] = allowed
            created.append(allowed)
        for row in (missed, allowed):
            if row is not None and row.blunder_id is None:
                row.blunder_id = b.id
        for card in by_blunder[b.id]:
            if card.card_type == "avoid":
                target, card_type = (missed, "find") if missed is not None else (allowed, "avoid")
            elif card.card_type == "punish" and allowed is not None:
                target, card_type = allowed, "spot"
            else:
                continue  # a missed tactic's punish card: no longer served, history kept (R5.2)
            await _repoint(db, card, target, card_type)
    return created


def delete_duplicate_avoid_cards(conn, game_id: int | None = None) -> int:
    """Deletes, with their review history, the avoid cards of moves that were also a missed
    tactic: the find card drills that same position (owner, 2026-12-05). ``conn`` is a sync
    connection; ``game_id`` limits it to one game. Returns how many cards went."""
    sql = (
        "SELECT c.id FROM review_cards AS c JOIN tactics AS t ON t.id = c.tactic_id"
        " WHERE c.kind = 'tactic' AND c.card_type = 'avoid' AND EXISTS ("
        "SELECT 1 FROM tactics AS m WHERE m.game_id = t.game_id AND m.ply = t.ply"
        " AND m.outcome = 'missed')"
    )
    params: tuple = ()
    if game_id is not None:
        sql += " AND t.game_id = ?"
        params = (game_id,)
    ids = [row[0] for row in conn.exec_driver_sql(sql, params)]
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ",".join("?" * len(chunk))
        conn.exec_driver_sql(f"DELETE FROM review_logs WHERE card_id IN ({marks})", tuple(chunk))
        conn.exec_driver_sql(f"DELETE FROM review_cards WHERE id IN ({marks})", tuple(chunk))
    return len(ids)


async def _create_cards(db: AsyncSession, user_id: int, tactics: list[Tactic]) -> None:
    """missed: find per winner step; allowed: spot per winner step + avoid 0; found: none.
    No avoid card when the same move was also missed: the find card drills that position.
    Never a second card in a slot."""
    missed_plies = {
        tuple(r) for r in await db.execute(
            select(Tactic.game_id, Tactic.ply).where(
                Tactic.game_id.in_({t.game_id for t in tactics}), Tactic.outcome == "missed"
            )
        )
    }
    for tactic in tactics:
        if tactic.outcome == "found":
            continue
        steps = range(_winner_steps(json.loads(tactic.line)))
        if tactic.outcome == "missed":
            wanted = [("find", s) for s in steps]
        else:
            wanted = [("spot", s) for s in steps]
            if (tactic.game_id, tactic.ply) not in missed_plies:
                wanted.append(("avoid", 0))
        have = {tuple(r) for r in await db.execute(
            select(ReviewCard.card_type, ReviewCard.step).where(ReviewCard.tactic_id == tactic.id)
        )}
        for card_type, step in wanted:
            if (card_type, step) not in have:
                db.add(new_review_card(
                    user_id=user_id, kind="tactic", card_type=card_type, step=step,
                    tactic_id=tactic.id,
                ))
    await db.flush()


async def migrate_game_without_moves(db: AsyncSession, game: AnalyzedGame) -> None:
    """A game without moves (``positions`` NULL: Lichess no longer has it, or its moves
    aren't fetched yet) can't be checked, but its blunder cards still move (R5: no card is
    lost): every blunder with cards becomes the no-theme fallback tactic, no engine. The game
    is marked checked; when its moves arrive later the move backfill clears the mark, so it
    is then checked properly. The caller commits."""
    if game.tactics_version == DETECTOR_VERSION:
        return
    rows: dict[tuple[int, str], Tactic] = {
        (t.ply, t.outcome): t
        for t in (await db.scalars(select(Tactic).where(Tactic.game_id == game.id))).all()
    }
    created = await _migrate_blunder_cards(db, game, rows)
    await _create_cards(db, game.user_id, created)
    game.tactics_version = DETECTOR_VERSION
    await db.flush()


async def process_game(db: AsyncSession, engine, game: AnalyzedGame) -> int:
    """Find, store and card one game's tactics; returns how many tactics were written.

    Skips a game already checked with DETECTOR_VERSION. A game without moves only gets its
    blunder cards moved (``migrate_game_without_moves``, no engine). The engine work runs
    before anything is written. Rows are upserted on (game_id, ply, outcome), so an older
    version's rows are re-tagged in place; a row the rules no longer find is left as it is.
    The game's blunder cards are moved onto the tactics before new cards are made, so a slot
    a migrated card fills never gets a second card. The caller commits.
    """
    if game.tactics_version == DETECTOR_VERSION:
        return 0
    if not game.positions:
        await migrate_game_without_moves(db, game)
        return 0
    positions = json.loads(game.positions)
    found = await _findings(engine, positions, game.user_color, game.initial_eval_cp)

    rows: dict[tuple[int, str], Tactic] = {
        (t.ply, t.outcome): t
        for t in (await db.scalars(select(Tactic).where(Tactic.game_id == game.id))).all()
    }
    written: list[Tactic] = []
    for cand, board, finding in found:
        key = (cand.ply, finding.outcome)
        if any((t.ply, t.outcome) == key for t in written):
            continue
        values = _tactic_values(positions, cand, board, finding)
        if values is None:
            continue
        row = rows.get(key)
        if row is None:
            row = Tactic(user_id=game.user_id, game_id=game.id, ply=cand.ply,
                         outcome=finding.outcome, **values)
            db.add(row)
            rows[key] = row
        else:
            for column, value in values.items():
                setattr(row, column, value)
        written.append(row)
    for key, row in rows.items():
        if row not in written:
            logger.debug(f"Game {game.id}: tactic {row.id} {key} no longer found, left as is")
    await db.flush()

    created = await _migrate_blunder_cards(db, game, rows)
    await _create_cards(db, game.user_id, written + created)
    # A re-tag can find a missed tactic where an avoid card already drills the move
    await db.run_sync(lambda s: delete_duplicate_avoid_cards(s.connection(), game.id))
    game.tactics_version = DETECTOR_VERSION
    await db.flush()
    return len(written)
