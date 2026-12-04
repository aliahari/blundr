# Woodpecker drills (Phase 3, F3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development
> (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** a Woodpecker tab under Tactics: make a fixed, mixed set of tactics from your own games,
solve it cycle after cycle against the clock, and see each cycle's time and accuracy, until the
set is done.

**Spec (read first):** [woodpecker.md](woodpecker.md). Decisions there are settled; don't reopen
them. Background: [requirements.md](requirements.md) (F1 is built), [design.md](design.md) (D1
the `tactics` table and `line` JSON, D7 the trainer).

**Architecture:** three new tables (`woodpecker_sets`, `woodpecker_set_items`,
`woodpecker_attempts`), a service with pure helpers, a router at `/api/woodpecker`, and the
trainer's board split into a shared `TacticLinePlayer` used by review and drill.

**Tech stack:** FastAPI, async SQLAlchemy/aiosqlite, python-chess, React 18 + TypeScript,
react-router-dom 6, react-chessboard, chess.js.

## Global constraints

- **Never touch SM-2.** No Woodpecker code writes or updates `review_cards` or `review_logs`.
- New tables come from `Base.metadata.create_all`; the partial unique index
  `ux_woodpecker_sets_active` is created in `app/db.py`'s `create_tables()` with
  `CREATE UNIQUE INDEX IF NOT EXISTS ux_woodpecker_sets_active ON woodpecker_sets (user_id)
  WHERE status = 'active'`. No Alembic.
- New settings `WOODPECKER_DONE_SECONDS: float = 10.0`, `WOODPECKER_DONE_ACCURACY: float = 0.9`
  go in `app/config.py` **and** the backend `environment:` block of `docker-compose.yml`.
- Tests write rows straight into the test DB with `sqlite3` (see `tests/test_tactics_api.py`'s
  `_con`, `_game`, `_tactic`, and `tests/helpers.py`'s `make_user`, `user_id`); use the shared
  `client` from `tests/conftest.py`, never a second `TestClient`.
- `make lint` stays at 0 errors. Run the touched test files while iterating, `uv run pytest`
  before each commit, `cd frontend && npm run build` after frontend changes.
- Work on a branch (`claude/woodpecker`), never on `main`. One PR at the end, against `main`,
  with auto-merge on.

## Review focus

1. **Idempotency:** a retried attempt post for the same `(item_id, cycle)` → one row, no double
   count, no second cycle end.
2. **Cycle boundaries:** the last attempt of a cycle returns the cycle end exactly once; `next`
   returns null until `next-cycle`; posting an attempt with an old `cycle` → 409.
3. **One active set:** concurrent or repeated `POST /sets` can't make two active sets (service
   check + the partial unique index).
4. **Months in the user's timezone:** a game at 2026-12-01 03:00 UTC is November for a user in
   `America/New_York`.
5. **Skipped positions** (unreplayable lines) never block a cycle and never count in accuracy.

---

### Task 1: Models, settings, index

**Files:** modify `app/models/db_models.py`, `app/db.py`, `app/config.py`, `docker-compose.yml`;
create `tests/test_woodpecker_model.py`.

**Interfaces:**

```python
class WoodpeckerSet(Base):       # __tablename__ = "woodpecker_sets"
    id, user_id (FK users.id, index), name: str(100), source: str(10)  # "month" | "recent"
    source_month: str(7) | None, size: int, status: str(10)  # "active" | "done" | "stopped"
    cycle: int = 1, created_at = utcnow, finished_at: datetime | None

class WoodpeckerItem(Base):      # "woodpecker_set_items"
    id, set_id (FK woodpecker_sets.id, index), kind: str(10) = "tactic",
    tactic_id (FK tactics.id, nullable), card_type: str(10)  # "find" | "spot"
    position: int, skip: bool = False (server_default "0")
    UniqueConstraint(set_id, tactic_id, card_type)

class WoodpeckerAttempt(Base):   # "woodpecker_attempts"
    id, user_id (FK, index), set_id (FK, index), item_id (FK woodpecker_set_items.id),
    cycle: int, correct: bool, seconds: float, attempted_at = utcnow
    UniqueConstraint(item_id, cycle)
```

- [x] Failing tests in `tests/test_woodpecker_model.py`:
  - `test_tables_exist`: `PRAGMA table_info` on the three tables lists every column above.
  - `test_one_active_set_per_user_index`: inserting two `status='active'` rows for one user via
    sqlite3 raises `sqlite3.IntegrityError`; an active plus a done row is fine; two users can each
    have an active set.
  - `test_attempt_unique_per_cycle`: two attempts with the same `(item_id, cycle)` →
    `IntegrityError`; the same item in cycle 2 is fine.
  - `test_settings_defaults`: `settings.WOODPECKER_DONE_SECONDS == 10.0`,
    `settings.WOODPECKER_DONE_ACCURACY == 0.9`.
- [x] Implement; tests pass; `make lint`.
- [x] Commit `Woodpecker: tables and settings`.

### Task 2: Pure helpers

**Files:** create `app/services/woodpecker_service.py` (pure part), `tests/test_woodpecker_pure.py`.

**Interfaces:**

```python
@dataclass(frozen=True)
class CycleStats:
    positions: int; correct: int; accuracy: float  # 0..1, 0.0 when positions == 0
    total_seconds: float; avg_seconds: float; slowest: list[int]  # up to 5 item ids, slowest first

def cycle_order(item_ids: list[int], set_id: int, cycle: int) -> list[int]
def cycle_summary(attempts: list[tuple[int, bool, float]]) -> CycleStats  # (item_id, correct, seconds)
def is_done(stats: CycleStats, *, accuracy: float | None = None, seconds: float | None = None) -> bool
    # None → the settings values; accuracy >= min and avg_seconds < max; False when positions == 0
def set_name(source: str, month: str | None, size: int, count: int) -> str
    # month "2026-11", count 50 → "November 2026 · 50 positions"; recent → "50 most recent"
def has_trainee_step(line_json: str) -> bool  # any ply with "accepted" not None; False on bad JSON
def card_type_for(outcome: str) -> str  # "missed" → "find", "allowed" → "spot", else ValueError
```

`cycle_order` uses `random.Random(f"{set_id}:{cycle}").shuffle` on a sorted copy.

- [x] Failing tests:
  - `test_cycle_order_is_a_permutation_and_stable`: same args → same list; it's a permutation.
  - `test_cycle_order_differs_between_cycles`: for ids 1..12, set 7, cycles 1 and 2 differ.
  - `test_cycle_summary`: `[(1,True,4),(2,False,20),(3,True,6)]` → positions 3, correct 2,
    accuracy 2/3, total 30, avg 10, slowest `[2,3,1]`.
  - `test_is_done_thresholds`: 11/12 right, avg 8 → True; 10/12, avg 8 → False; 12/12, avg 10.0
    → False (strictly under); empty → False.
  - `test_set_name`, `test_has_trainee_step` (find line, loser-only line → False, `"{"` → False),
    `test_card_type_for` (found → ValueError).
- [x] Implement; pass; lint. Commit `Woodpecker: cycle helpers`.

### Task 3: Share the tactic payload builder

**Files:** modify `app/routes/reviews.py`; tests in `tests/test_tactics_api.py` (existing ones
must still pass) and `tests/test_woodpecker_pure.py`.

Move `_push_legal` and `_tactic_moves` into a new module `app/services/tactic_payload.py` and add:

```python
async def tactic_payload(db, tactic: Tactic, card_type: str,
                         cards: dict[int, ReviewCard] | None = None,
                         due_ids: set[int] | None = None) -> TacticPractice
    # raises ValueError / AssertionError / KeyError when unreplayable (as today)
```

`reviews._tactic_practice` keeps its card lookup and calls `tactic_payload(db, tactic, card_type,
cards, due_ids)`. With `cards=None`, every move's `card_id` is None and `graded` False.

- [x] Failing test `test_tactic_payload_without_cards` (in `tests/test_woodpecker_api.py`, new): a
  find tactic with `FIND_LINE` (copy the fixture constants from `tests/test_tactics_api.py`) →
  2 trainee moves, both `card_id None`, `graded False`, `start_fen == FEN`.
- [x] Refactor; `uv run pytest tests/test_tactics_api.py tests/test_woodpecker_api.py` passes.
- [x] Commit `Tactic payload shared by review and drill`.

### Task 4: Service DB functions and the API

**Files:** modify `app/services/woodpecker_service.py`, `app/models/schemas.py`, `app/main.py`
(register router); create `app/routes/woodpecker.py`; tests `tests/test_woodpecker_api.py`.

**Interfaces** (service; see the spec's Design for behaviour):

```python
class ActiveSetExists(Exception): ...
class TooFewPositions(Exception):  # .count
    ...
MIN_POSITIONS = 10
SIZES = (25, 50, 100)

async def qualifying(db, user) -> list[tuple[Tactic, AnalyzedGame]]  # newest game first, has_trainee_step
async def available_months(db, user) -> list[tuple[str, int]]       # "YYYY-MM" in User.timezone, newest first
async def create_set(db, user, source: str, month: str | None, size: int) -> WoodpeckerSet
async def next_item(db, wset) -> WoodpeckerItem | None
async def record_attempt(db, user, wset, item_id: int, cycle: int, correct: bool,
                         seconds: float) -> CycleStats | None       # the cycle end, once
async def cycle_complete(db, wset) -> bool
async def start_next_cycle(db, wset) -> None                         # raises ValueError if not allowed
async def stop_set(db, wset) -> None
async def cycles(db, wset) -> list[tuple[int, CycleStats]]           # complete cycles only
```

Schemas (`app/models/schemas.py`): `WoodpeckerSourcesOut {months: list[{month, count}], recent:
int}`, `CreateSetRequest {source: Literal["month","recent"], month: str | None (pattern
^\d{4}-\d{2}$), size: Literal[25, 50, 100] = 50}`, `SlowPosition {item_id, seconds, san,
themes}`, `CycleOut`, `SetOut`, `WoodpeckerPosition {item_id, set_id, cycle, index, positions,
practice: TacticPractice}`, `AttemptRequest {item_id, cycle, correct: bool, seconds: float (gt 0,
le 600)}`, `AttemptOut {cycle_end: CycleOut | None, set: SetOut}`. Fields as in the spec.
`SlowPosition.san` = the first trainee move's SAN of the item's line.

Endpoints exactly as the spec's API table. A set of another user → 404. `GET /next` on a set
that isn't active → null. `record_attempt` uses sqlite `insert(...).on_conflict_do_nothing` on
`(item_id, cycle)` and returns a cycle end only if this call inserted the row and completed the
cycle. If the completed cycle `is_done`, the set becomes `done` with `finished_at`.

- [x] Failing tests in `tests/test_woodpecker_api.py` (build tactics with the `FIND_LINE` /
  `SPOT_LINE` fixtures; games with chosen `played_at`):
  - `test_sources_months_in_user_timezone`: user `America/New_York`, one game 2026-12-01 03:00
    UTC with 1 tactic, one 2026-12-02 12:00 with 1 → months `[("2026-12",1),("2026-11",1)]`.
  - `test_found_and_lineless_tactics_dont_qualify`: found tactic and a missed one whose line has
    no trainee ply → `recent == 0`.
  - `test_create_month_set_takes_all_when_fewer_than_size`: 30 qualifying in November →
    `POST {source:"month", month:"2026-11", size:50}` → `positions == 30`, name
    `"November 2026 · 30 positions"`.
  - `test_create_recent_takes_most_recent`: 30 qualifying, size 25 → the 25 newest games' tactics.
  - `test_too_few_is_400`: 8 qualifying → 400, detail mentions 8.
  - `test_second_active_set_is_409`; after `POST /stop` a new set can be made.
  - `test_card_type_from_outcome`: missed → item `find`, allowed → `spot`; the payload of a spot
    item starts after the user's move (`trainee_color` is the opponent's).
  - `test_making_and_drilling_never_touches_sm2`: count `review_cards` and `review_logs` rows
    (and the max `due_at`) before; make a set, drill a whole cycle → unchanged.
  - `test_cycle_runs_every_position_once`: 12 items; loop `GET next` / `POST attempt` → 12
    distinct item ids, then `next` is null and the last attempt returned `cycle_end`.
  - `test_attempt_is_idempotent`: same `(item_id, cycle)` twice → one row; `cycle_end` only once.
  - `test_old_cycle_attempt_is_409`: after `next-cycle`, posting with `cycle: 1` → 409.
  - `test_next_cycle_needs_complete_cycle`: before completion → 409; after → `cycle == 2` and the
    order differs from cycle 1.
  - `test_done_rule`: 12 items; 11 right at 8 s → `status "done"`; a fresh set with 10 right at
    8 s → still active, `target_seconds` after `next-cycle` = half of cycle 1's total.
  - `test_unreplayable_item_is_skipped`: one item whose tactic has an illegal line → never
    served, `skip` set, cycle completes with the others, `positions` excludes it.
  - `test_other_users_set_is_404`.
- [x] Implement; pass; lint; full `uv run pytest`.
- [x] Commit `Woodpecker: sets, cycles and attempts API`.

### Task 5: Shared player

**Files:** create `frontend/src/components/TacticLinePlayer.tsx`; modify
`frontend/src/components/TacticsPractice.tsx`.

**Interface:**

```ts
type DrillResult = { correct: boolean; seconds: number };
interface Props {
  practice: TacticPractice;
  mode: 'review' | 'drill';
  onFinished?: (r: DrillResult) => void; // called once, when the line ends
  onNext: () => void;                    // the "Next" button
  header?: React.ReactNode;              // drill: cycle / clock line above the prompt
}
```

Move the board, phases, `onPieceDrop`, the prompts and the done panel (theme chips, explanation,
game link) from `TacticsPractice.tsx` into it. Review mode: exactly today's behaviour (asks only
`graded` moves with a card, calls `answerCard`, posts `postTrainingRun('tactics', tactic_id)` at
the end). Drill mode: asks **every** `by === 'trainee'` move, never calls `answerCard` or
`postTrainingRun`, starts a `performance.now()` clock when the first trainee move is asked, stops
it when the last trainee move is played right, and calls `onFinished({correct: no wrong try,
seconds: min(elapsed, 600)})`. The done panel in drill mode shows "Solved in 6.2 s" or "Missed
… · 14.0 s". `TacticsPractice.tsx` keeps loading, empty states, review-more and `WeakThemes`.

- [x] Implement; `npm run build` passes.
- [x] Browser check (dev servers per `CLAUDE.md`): the Review tab still plays a due tactic, grades
  it and moves the ring, as before.
- [x] Commit `Tactics: board player shared by review and drill`.

### Task 6: Tactics tabs, sets page, drill page

**Files:** modify `frontend/src/App.tsx`, `frontend/src/services/api.ts`, the types file beside
`TacticPractice`, the stylesheet; create `frontend/src/pages/TacticsLayout.tsx`,
`frontend/src/pages/WoodpeckerPage.tsx`, `frontend/src/pages/WoodpeckerDrill.tsx`.

- Routes: `/tactics` → `TacticsLayout` (a `learn-tabs` nav with `NavLink`s "Review" →
  `/tactics` (`end`), "Woodpecker" → `/tactics/woodpecker`, then `<Outlet/>`, as
  `OpeningsPage.tsx` does), index → `TacticsPage`, `woodpecker` → `WoodpeckerPage`,
  `woodpecker/:setId` → `WoodpeckerDrill`.
- `api.ts`: `getWoodpeckerSources`, `getWoodpeckerSets`, `createWoodpeckerSet`,
  `getWoodpeckerSet`, `getWoodpeckerNext`, `postWoodpeckerAttempt`, `startWoodpeckerCycle`,
  `stopWoodpeckerSet` (through `authFetch`, as the others).
- `WoodpeckerPage`: as the spec's W4. The New set form only when no set is active. A short
  line under the heading: "Solve the same set again and again, faster each time. Done when a
  cycle is 90% right at under 10 s a position."
- `WoodpeckerDrill`: as the spec's W2, W3, W5. Header "Cycle 2 · 32 / 50 · target 24:00 · this
  cycle 11:20". On `onFinished`, post the attempt (one retry on failure, then show an error);
  on the first finish of the visit, `postTrainingRun('tactics', \`woodpecker:${setId}\`)` once
  (a `useRef` flag). When the response has `cycle_end`, show the summary (this cycle vs the
  previous: time, accuracy; the 5 slowest with SAN and time) and "Start cycle N+1" or "Set
  done." Stop set with `window.confirm`.
- Durations: `m:ss` under an hour, `h:mm:ss` above (a small helper in the page or `utils/`).

- [x] Implement; `npm run build` passes.
- [x] Browser check, with screenshots: make a set from a month; drill 3 positions (one wrong);
  leave and Continue resumes at the 4th; the tactics ring moved by exactly 1; finish a small
  cycle (make a set where few tactics exist, or shrink one in the dev DB) and see the summary and
  "Start cycle 2" with a target; stop the set; 375 px width.
- [x] Commit `Tactics: Woodpecker tab, sets and drill`.

### Task 7: Docs and PR

**Files:** `CLAUDE.md` (architecture bullet under Tactics for `woodpecker_service` /
`routes/woodpecker.py` / the tables; a project-log entry: what shipped, "new tables only, no
migration of existing ones", follow-ups: opening positions in Woodpecker, tuning
`WOODPECKER_DONE_SECONDS` once real times exist), `specs/roadmap.md` (Phase 3: Woodpecker
shipped).

- [x] Full `uv run pytest`, `make lint`, `npm run build` pass.
- [x] Commit `docs: Woodpecker shipped`; push the branch; open a PR against `main`; turn on
  auto-merge.
