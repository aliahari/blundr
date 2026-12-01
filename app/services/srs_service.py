"""
Spaced repetition scheduling (SM-2, right or wrong — no grade buttons).

A right answer is SM-2 quality 4 ("good"): 1 day → 6 days → interval*ease,
with the ease unchanged. A wrong answer starts the card over from scratch:
streak and interval to zero, ease back to DEFAULT_EASE, due in 10 minutes.
Since the ease never moves, every card follows the same ladder: 1, 6, 15,
37.5, 94… days.
"""
from datetime import UTC, date, datetime, timedelta

from ..models.db_models import ReviewCard

DEFAULT_EASE = 2.5
AGAIN_DELAY = timedelta(minutes=10)
MASTERED_REPETITIONS = 3  # consecutive successful reviews to count as mastered


def apply_answer(card: ReviewCard, correct: bool, now: datetime | None = None) -> ReviewCard:
    """
    Mutate a ReviewCard's scheduling state for a right or wrong answer.

    Args:
        card: The card to update (mutated in place and returned)
        correct: Whether the user played the right move
        now: Injectable clock for tests
    """
    now = now or datetime.now(UTC).replace(tzinfo=None)

    if correct:
        if card.repetitions == 0:
            card.interval_days = 1.0
        elif card.repetitions == 1:
            card.interval_days = 6.0
        else:
            card.interval_days = round(card.interval_days * card.ease, 1)
        card.repetitions += 1
        card.due_at = now + timedelta(days=card.interval_days)
    else:
        card.repetitions = 0
        card.interval_days = 0.0
        card.ease = DEFAULT_EASE
        card.lapses += 1
        card.due_at = now + AGAIN_DELAY

    card.last_reviewed_at = now
    return card


def mastered_percentage_by_day(
    card_created: dict[int, date],
    logs: list[tuple[int, str, datetime]],
    days: list[date],
) -> list[float | None]:
    """
    Reconstruct the day-end "mastered %" for each day by replaying the
    review history: a card's repetition streak resets on "again" and grows
    on "good" (mirroring apply_answer), and a card counts as mastered
    while its streak is >= MASTERED_REPETITIONS.

    Args:
        card_created: card_id -> date the card came into existence
        logs: (card_id, grade, reviewed_at) review history, any order
        days: ordered days to snapshot

    Returns:
        One value per day: mastered/existing*100, or None for days with no
        cards yet (a gap, not a zero — there was nothing to master).
    """
    reps: dict[int, int] = dict.fromkeys(card_created, 0)
    ordered = sorted(logs, key=lambda entry: entry[2])
    li = 0
    out: list[float | None] = []

    for d in days:
        while li < len(ordered) and ordered[li][2].date() <= d:
            cid, grade, _ = ordered[li]
            if cid in reps:
                reps[cid] = 0 if grade == "again" else reps[cid] + 1
            li += 1

        existing = [cid for cid, created in card_created.items() if created <= d]
        if not existing:
            out.append(None)
        else:
            mastered = sum(1 for cid in existing if reps[cid] >= MASTERED_REPETITIONS)
            out.append(round(100 * mastered / len(existing), 1))
    return out
