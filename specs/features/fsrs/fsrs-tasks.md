# FSRS replaces SM-2: implementation plan

Spec: [fsrs.md](fsrs.md). Read it first; every task below assumes its Design section.

Work on a branch off `main` (e.g. `claude/fsrs`), one commit per task, PR against `main` with
auto-merge. The change migrates `review_cards`: the PR description says "back up the production
database before deploy" (command in CLAUDE.md Notes).

Global rules:
- Only `srs_service.py` talks to the `fsrs` package. Everything else keeps calling
  `apply_answer(card, correct, now=None)`.
- py-fsrs wants UTC-aware datetimes; the database stores naive UTC. Convert only in
  `srs_service`'s helpers.
- Tests never depend on fuzzing: `tests/conftest.py` sets `SRS_FUZZ=false` alongside
  `DATABASE_URL`, before `app.config` is imported.
- While iterating run the test files you touched; before each commit `uv run pytest` and
  `make lint` (0 errors).

## Task 1: Dependency, settings, columns

**Files:** `pyproject.toml` + `uv.lock`, `app/config.py`, `docker-compose.yml`,
`app/models/db_models.py`, `app/db.py`, `tests/conftest.py`, `tests/test_migrations.py`.

- [ ] `uv add "fsrs>=6.3,<7"` (not the `[optimizer]` extra). Check in `uv.lock` that it pulls no
  heavy dependency (no torch); if it does, stop and report.
- [ ] Settings in `config.py`, each with a one-line comment pointing to
  `specs/features/fsrs/fsrs.md`: `SRS_DESIRED_RETENTION: float = 0.9`,
  `SRS_MAX_INTERVAL_DAYS: int = 365`, `SRS_FUZZ: bool = True`,
  `SRS_FSRS_PARAMETERS: Annotated[list[float], NoDecode] = []`, comma-separated, parsed by a
  before-validator like `CORS_ORIGINS` (empty string → `[]`).
- [ ] The same four in the backend `environment:` block of `docker-compose.yml`, e.g.
  `SRS_DESIRED_RETENTION: ${SRS_DESIRED_RETENTION:-0.9}`, `SRS_FSRS_PARAMETERS: ${SRS_FSRS_PARAMETERS:-}`.
- [ ] `ReviewCard`: `stability: Mapped[float | None]`, `difficulty: Mapped[float | None]`,
  `fsrs_state: Mapped[int | None]`, `fsrs_step: Mapped[int | None]`, all nullable, no default.
  Update the class docstring ("SM-2 spaced-repetition state" → FSRS state, SM-2 columns kept for readers).
- [ ] `db.create_tables()`: `await _add_missing_columns(conn, "review_cards", [("stability",
  "REAL"), ("difficulty", "REAL"), ("fsrs_state", "INTEGER"), ("fsrs_step", "INTEGER")])`, placed
  after the `_rebuild_review_cards` check (a rebuilt table already has them).
- [ ] `tests/conftest.py`: `os.environ.setdefault("SRS_FUZZ", "false")` next to `DATABASE_URL`.
- [ ] Test in `tests/test_migrations.py`, following its existing old-schema pattern:
  `test_review_cards_gain_fsrs_columns`: a database with the current `review_cards` minus the
  four columns and one card → after `create_tables()` the columns exist, the card's are NULL,
  its other fields unchanged.
- [ ] Commit `FSRS: dependency, settings and card columns`.

## Task 2: `apply_answer` on FSRS

**Files:** `app/services/srs_service.py`, `tests/test_srs_answers.py`,
`tests/test_blundr_features.py` (`TestSM2`), any other test the full suite shows asserting SM-2
intervals.

**Interfaces** (in `srs_service`):
```python
def make_scheduler(retention: float | None = None) -> fsrs.Scheduler
    # parameters from settings.SRS_FSRS_PARAMETERS (or fsrs defaults when empty),
    # desired_retention = retention or settings.SRS_DESIRED_RETENTION,
    # learning_steps=(timedelta(minutes=10),), relearning_steps=(timedelta(minutes=10),),
    # maximum_interval=settings.SRS_MAX_INTERVAL_DAYS, enable_fuzzing=settings.SRS_FUZZ
SCHEDULER = make_scheduler()
def to_fsrs_card(card: ReviewCard) -> fsrs.Card          # stability None → new Card
def from_fsrs_card(card: ReviewCard, fc: fsrs.Card, now: datetime) -> None
def apply_answer(card: ReviewCard, correct: bool, now: datetime | None = None,
                 scheduler: fsrs.Scheduler | None = None) -> ReviewCard
```
Keep `MASTERED_REPETITIONS` and `mastered_percentage_by_day` unchanged; keep `DEFAULT_EASE`
(still the column default). Remove `AGAIN_DELAY` if nothing else uses it. Rewrite the module
docstring for FSRS. Before coding, check the installed `fsrs.Card` constructor
(`python -c "import fsrs, inspect; print(inspect.signature(fsrs.Card))"`) and `review_card`'s
signature, and use them as they are.

`apply_answer` (spec, "`apply_answer`"): rate `Good`/`Again`, `review_datetime=now` (aware);
write back the four FSRS columns, `due_at` naive, `last_reviewed_at = now`; right →
`repetitions += 1`, wrong → `repetitions = 0`, `lapses += 1`; `interval_days =
round((due_at − now).total_seconds() / 86400, 1)`; `ease` untouched.

- [ ] Replace `tests/test_srs_answers.py`'s `test_correct_ladder` and `test_wrong_resets` with
  (all with `now` injected, fuzzing off):
  - `test_new_card_right`: new card, right → `fsrs_state == 2`, `stability` set,
    `1.0 <= interval_days <= 4.0`, `due_at == NOW + timedelta(days=…)` matching `interval_days`
    within 0.1, `repetitions == 1`, `lapses == 0`, `last_reviewed_at == NOW`.
  - `test_new_card_wrong`: new card, wrong → `due_at == NOW + 10 min`, `repetitions == 0`,
    `lapses == 1`, `interval_days == 0.0`.
  - `test_right_on_time_grows`: new card answered right 5 times, each at its `due_at` → each
    interval larger than the last, the last > 30 days.
  - `test_lapse_keeps_some_memory`: a card in Review with `stability=40`, `difficulty=5`,
    `last_reviewed_at = NOW − 40 days`, answered wrong at NOW → `due_at == NOW + 10 min`,
    `fsrs_state == 3`; answered right at NOW + 10 min → `1.0 < interval_days < 40`.
  - `test_overdue_right_counts_more`: two identical Review cards (`stability=10`,
    `last_reviewed_at = T0`); answered right at T0 + 10 days and T0 + 30 days → the second
    interval is longer.
  - `test_introduced_card_is_new`: `stability=None` but `last_reviewed_at` set (a course
    "introduced" card) → answered right, same `interval_days` as `test_new_card_right`.
  - `test_retention_changes_interval`: same Review card through `make_scheduler(0.8)` and
    `make_scheduler(0.95)` → the 0.8 interval is longer.
  - `test_max_interval`: Review card with `stability=5000` answered right on time →
    `interval_days <= 365`.
  - `test_ease_untouched`: a card with `ease=1.7` answered right and wrong → still 1.7.
- [ ] `test_answer_endpoint_logs` and `test_old_grade_body_rejected` stay as they are and pass.
- [ ] `TestSM2` in `tests/test_blundr_features.py`: rename `TestScheduling`; keep
  `test_right_answer_never_changes_ease`; in `test_wrong_after_right_starts_over` replace
  `interval_days == 1.0` with `interval_days > 0` (repetitions 1, lapses 1 stay).
- [ ] Run `uv run pytest tests/test_srs_answers.py tests/test_blundr_features.py -v` → fail,
  implement, → pass.
- [ ] Full suite. Fix any other test that pinned an SM-2 interval by asserting the behaviour it
  meant (due later / due now), not FSRS's exact numbers. Don't change app code outside
  `srs_service` to make a test pass; if one needs it, stop and report.
- [ ] Commit `Reviews: schedule answers with FSRS`.

## Task 3: Replay history into FSRS state

**Files:** `app/db.py`, `app/services/srs_service.py`, `tests/test_migrations.py` (or a new
`tests/test_fsrs_backfill.py`).

**Interfaces:**
```python
# srs_service — pure, no database
def replay(grades: list[tuple[str, datetime]], scheduler: fsrs.Scheduler | None = None) -> fsrs.Card
    # grades: (ReviewLog.grade, reviewed_at naive UTC) in order; "again"→Again,
    # "good"→Good, "easy"→Easy; unknown grades skipped
# db.py — sync, run with conn.run_sync
def _backfill_fsrs_state(conn) -> None
```

`_backfill_fsrs_state`: select ids of cards with `stability IS NULL` and at least one
`review_logs` row; load their logs ordered by `card_id, reviewed_at, id`; `replay()` each; write
only `stability, difficulty, fsrs_state, fsrs_step` with `executemany`, 500 cards per batch;
log one INFO line with the count. Never touch `due_at`, `interval_days`, `repetitions`, `lapses`,
`ease`, `last_reviewed_at`. Call it from `create_tables()` after Task 1's columns.

- [ ] Tests:
  - `test_replay_matches_live_answers`: answering a new card good, good, again, good with
    `apply_answer` at given times gives the same stability/difficulty/state/step as `replay()`
    of the same grades and times.
  - `test_replay_easy`: `[("easy", t)]` → stability larger than `[("good", t)]`.
  - `test_backfill_sets_state_keeps_due`: a card with 3 logs and a set `due_at`,
    `interval_days`, `repetitions` → after `create_tables()`, FSRS columns equal `replay()` of
    its logs; the other columns unchanged.
  - `test_backfill_skips_cards_without_logs`: a new card and an introduced card (no logs) stay
    NULL.
  - `test_backfill_idempotent`: running it twice changes nothing the second time (compare rows);
    a card that already has `stability` is never replayed.
- [ ] Fail → implement → pass; full suite; `make lint`.
- [ ] Time it on a copy of the local `blundr.db` (`cp` the db + `-wal`/`-shm` to the
  scratchpad, point `DATABASE_URL` at it, run `create_tables()`); put the time and card count in
  the PR description.
- [ ] Commit `FSRS: rebuild card state from review history`.

## Task 4: Docs

**Files:** `CLAUDE.md`, `specs/roadmap.md`.

- [ ] CLAUDE.md, Architecture: replace the `services/srs_service.py` bullet (SM-2 →
  FSRS via py-fsrs, right = `Good`, wrong = `Again`, 10-minute (re)learning step, settings
  `SRS_*`, SM-2 columns still filled for readers, `ease` frozen). Data model: mention the four
  FSRS columns. Project log entry (newest first): what shipped, "back up before deploy",
  follow-ups (optimizer script, solve time as grade, retention setting).
- [ ] `specs/roadmap.md` Phase 2: "SM-2 stays for now; FSRS is still an open question" →
  "*Changed 2026-12-04:* FSRS replaced SM-2 ([fsrs](features/fsrs/fsrs.md))."
- [ ] Commit `docs: FSRS in CLAUDE.md and the roadmap`; open the PR.
