"""
Spaced repetition scheduling with FSRS (specs/features/fsrs/fsrs.md), right
or wrong — no grade buttons.

A right answer is FSRS `Good`, a wrong one `Again`. FSRS keeps each card's
stability (days until recall falls to 90%) and difficulty and schedules the
next review for SRS_DESIRED_RETENTION; a wrong answer lowers stability
instead of erasing it, and comes back after one 10-minute (re)learning step.

This is the only module that talks to the `fsrs` package. py-fsrs works in
UTC-aware datetimes; the database stores naive UTC, so the conversion lives
in to_fsrs_card() / from_fsrs_card() and nowhere else.

The SM-2 columns are still filled for their readers: `repetitions` counts
consecutive right answers, `lapses` wrong ones, `interval_days` is the
interval just scheduled; `ease` is no longer touched.
"""
from datetime import UTC, date, datetime, timedelta

import fsrs

from ..config import settings
from ..models.db_models import ReviewCard

DEFAULT_EASE = 2.5  # still the ease column's default; FSRS never reads it
MASTERED_REPETITIONS = 3  # consecutive successful reviews to count as mastered
_STEP = (timedelta(minutes=10),)


def make_scheduler(retention: float | None = None) -> fsrs.Scheduler:
    """The FSRS scheduler from settings (default parameters unless SRS_FSRS_PARAMETERS)."""
    kwargs = {}
    if settings.SRS_FSRS_PARAMETERS:
        kwargs["parameters"] = tuple(settings.SRS_FSRS_PARAMETERS)
    return fsrs.Scheduler(
        desired_retention=retention or settings.SRS_DESIRED_RETENTION,
        learning_steps=_STEP,
        relearning_steps=_STEP,
        maximum_interval=settings.SRS_MAX_INTERVAL_DAYS,
        enable_fuzzing=settings.SRS_FUZZ,
        **kwargs,
    )


SCHEDULER = make_scheduler()


def _aware(moment: datetime | None) -> datetime | None:
    """Naive UTC (as stored) -> UTC-aware (as py-fsrs wants)."""
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


def _naive(moment: datetime) -> datetime:
    """UTC-aware -> naive UTC, as the database stores it."""
    return moment.astimezone(UTC).replace(tzinfo=None)


def to_fsrs_card(card: ReviewCard) -> fsrs.Card:
    """
    The row's FSRS card. No stability means FSRS has never scheduled it: a
    new card, whatever `last_reviewed_at` says (a course "introduced" card
    has it set without a review).
    """
    card_id = card.id or 0  # never None: py-fsrs would sleep 1 ms to make one
    if card.stability is None:
        return fsrs.Card(card_id=card_id)
    return fsrs.Card(
        card_id=card_id,
        state=fsrs.State(card.fsrs_state),
        step=card.fsrs_step,
        stability=card.stability,
        difficulty=card.difficulty,
        due=_aware(card.due_at),
        last_review=_aware(card.last_reviewed_at),
    )


def from_fsrs_card(card: ReviewCard, fc: fsrs.Card, now: datetime) -> None:
    """Write an FSRS card's state, its due date and `interval_days` back to the row."""
    now = _naive(_aware(now))
    card.stability = fc.stability
    card.difficulty = fc.difficulty
    card.fsrs_state = int(fc.state)
    card.fsrs_step = fc.step
    card.due_at = _naive(fc.due)
    card.interval_days = round((card.due_at - now).total_seconds() / 86400, 1)


def apply_answer(
    card: ReviewCard,
    correct: bool,
    now: datetime | None = None,
    scheduler: fsrs.Scheduler | None = None,
) -> ReviewCard:
    """
    Mutate a ReviewCard's scheduling state for a right or wrong answer.

    Args:
        card: The card to update (mutated in place and returned)
        correct: Whether the user played the right move
        now: Injectable clock for tests (naive UTC)
        scheduler: Another scheduler (tests); default SCHEDULER
    """
    now = _naive(_aware(now)) if now else datetime.now(UTC).replace(tzinfo=None)
    rating = fsrs.Rating.Good if correct else fsrs.Rating.Again
    fc, _ = (scheduler or SCHEDULER).review_card(
        to_fsrs_card(card), rating, review_datetime=_aware(now)
    )
    from_fsrs_card(card, fc, now)
    card.last_reviewed_at = now
    if correct:
        card.repetitions += 1
    else:
        card.repetitions = 0
        card.lapses += 1
    return card


_LOG_RATINGS = {"again": fsrs.Rating.Again, "good": fsrs.Rating.Good, "easy": fsrs.Rating.Easy}


def replay(
    grades: list[tuple[str, datetime]],
    scheduler: fsrs.Scheduler | None = None,
) -> fsrs.Card:
    """
    A card's FSRS state rebuilt from its review history: a new card answered
    with each ReviewLog grade at its time, in the order given. "easy" (from
    before right/wrong answers) is FSRS Easy; unknown grades are skipped.

    Args:
        grades: (ReviewLog.grade, reviewed_at naive UTC), oldest first
        scheduler: Another scheduler (tests); default SCHEDULER
    """
    scheduler = scheduler or SCHEDULER
    card = fsrs.Card(card_id=0)
    for grade, reviewed_at in grades:
        rating = _LOG_RATINGS.get(grade)
        if rating is not None:
            card, _ = scheduler.review_card(card, rating, review_datetime=_aware(reviewed_at))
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
