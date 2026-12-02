"""
Checking games against the user's repertoire (specs/features/02-openings,
design D6; R6.1-R6.5).

Each game is checked once, the first time it has moves and the user has a
repertoire for its colour: it gets `repertoire_checked_at`, and
`repertoire_plies` (how many plies it followed the repertoire), and
`repertoire_exit_ply` when it left the repertoire, with a
`repertoire_deviations` row. A game whose colour has no repertoire yet stays
unchecked, so the first positions the user accepts are checked against all
their games.

- The user left the repertoire (a course line, the only moves trained): that
  move's card is answered wrong and starts over (srs_service.apply_answer),
  when the game was played after the card was made.
- The opponent left it with a blunder, and the game has stored evaluations:
  the engine's best reply is stored as `punish_uci` and becomes a punish
  card. A game is checked only once, so a punish card the user removes is
  never made again.

Called after each analyzed game and after each backfill batch. When the
user changes the repertoire, `recheck_games` first reopens that colour's
games that followed it to its end (no recorded deviation), so a repertoire
built one move at a time keeps finding where games leave it. The caller
commits.
"""
import json
import logging
from collections.abc import Iterable

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models.db_models import (
    TRAINED,
    AnalyzedGame,
    RepertoireDeviation,
    RepertoireMove,
    ReviewCard,
    ReviewLog,
    TheoryMove,
    new_review_card,
    utcnow,
)
from .repertoire_service import follow_repertoire, punish_move
from .srs_service import apply_answer

logger = logging.getLogger(__name__)


async def check_games(
    db: AsyncSession, user_id: int, game_ids: Iterable[int] | None = None
) -> int:
    """
    Check the user's unchecked games (only `game_ids`, if given) against
    their repertoire. Returns how many games were checked.
    """
    repertoires: dict[str, dict[str, str]] = {"white": {}, "black": {}}
    for color, key, uci in (await db.execute(
        select(RepertoireMove.color, RepertoireMove.position_key, RepertoireMove.move_uci)
        .where(RepertoireMove.user_id == user_id, TRAINED)
    )).all():
        repertoires[color][key] = uci
    colors = [color for color, moves in repertoires.items() if moves]
    if not colors:
        return 0

    query = select(AnalyzedGame).where(
        AnalyzedGame.user_id == user_id,
        AnalyzedGame.repertoire_checked_at.is_(None),
        AnalyzedGame.positions.is_not(None),
        AnalyzedGame.user_color.in_(colors),
    )
    if game_ids is not None:
        ids = list(game_ids)
        if not ids:
            return 0
        query = query.where(AnalyzedGame.id.in_(ids))
    games = (await db.scalars(query.order_by(AnalyzedGame.id))).all()

    now = utcnow()
    found = 0
    for game in games:
        positions = json.loads(game.positions)
        deviation, followed = follow_repertoire(
            positions, game.user_color, repertoires[game.user_color]
        )
        game.repertoire_checked_at = now
        game.repertoire_exit_ply = deviation.ply if deviation else None
        game.repertoire_plies = followed
        if deviation is None:
            continue
        if await db.scalar(
            select(RepertoireDeviation.id).where(RepertoireDeviation.game_id == game.id)
        ) is not None:
            continue  # recorded before; never make its cards again
        found += 1

        punish_uci = None
        if deviation.side == "opponent":
            punish_uci = punish_move(
                positions, deviation.ply, game.initial_eval_cp,
                settings.BLUNDER_WINPROB_THRESHOLD, settings.BLUNDER_MIN_WINPROB_BEFORE,
            )
        played_was_theory = await db.scalar(
            select(TheoryMove.move_uci).where(
                TheoryMove.position_key == deviation.position_key,
                TheoryMove.move_uci == deviation.played_uci,
            )
        ) is not None
        row = RepertoireDeviation(
            user_id=user_id, game_id=game.id, ply=deviation.ply, side=deviation.side,
            position_key=deviation.position_key, expected_uci=deviation.expected_uci,
            played_uci=deviation.played_uci, punish_uci=punish_uci,
            played_was_theory=played_was_theory,
        )
        db.add(row)
        await db.flush()

        if punish_uci is not None:
            db.add(new_review_card(
                user_id=user_id, kind="deviation", card_type="punish",
                repertoire_deviation_id=row.id,
            ))
        if deviation.side == "user":
            await _forgotten(db, user_id, game, deviation.position_key)

    if games:
        logger.info(f"Repertoire check for user {user_id}: {len(games)} games, {found} deviations")
    return len(games)


async def _forgotten(db: AsyncSession, user_id: int, game: AnalyzedGame, key: str) -> None:
    """The user left a course line in a game: that move's card is answered wrong
    (course-openings.md), so it starts over. Only for a game played after the card
    was made; a game from before the move was learned changes nothing. Runs once
    per game: a game's deviation is recorded once."""
    card = await db.scalar(
        select(ReviewCard)
        .join(RepertoireMove, RepertoireMove.id == ReviewCard.repertoire_move_id)
        .where(RepertoireMove.user_id == user_id, RepertoireMove.color == game.user_color,
               RepertoireMove.position_key == key, TRAINED)
    )
    if card is None or game.played_at < card.created_at:
        return
    apply_answer(card, False)
    db.add(ReviewLog(user_id=user_id, card_id=card.id, grade="again"))


async def recheck_games(db: AsyncSession, user_id: int, color: str) -> int:
    """
    After a change to the user's `color` repertoire: check again that colour's
    games that followed the repertoire to its end, then check unchecked games.
    Games that left the repertoire keep their recorded deviation. Returns how
    many games were checked.
    """
    await db.execute(
        update(AnalyzedGame)
        .where(
            AnalyzedGame.user_id == user_id,
            AnalyzedGame.user_color == color,
            AnalyzedGame.repertoire_checked_at.is_not(None),
            AnalyzedGame.repertoire_exit_ply.is_(None),
        )
        .values(repertoire_checked_at=None, repertoire_plies=None)  # unchecked: no depth
        .execution_options(synchronize_session=False)
    )
    return await check_games(db, user_id)
