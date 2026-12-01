# Tactics Trainer (Phase 3, F1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace blunder training with a tactics trainer: tactics the user missed or allowed,
found from stored evals, checked deeper with Stockfish, tagged by our own theme rules, trained
move by move.

**Architecture:** Pure candidate finder over `AnalyzedGame.positions` → engine deep check per
candidate → pure theme rules → `tactics` rows + `ReviewCard(kind="tactic")`. Runs after each
analysed game and as a resumable per-user backfill that also re-points old blunder cards.
A new line-style review endpoint and a Tactics tab replace the blunder flow.

**Tech Stack:** FastAPI, async SQLAlchemy/aiosqlite, python-chess + Stockfish, React 18 +
TypeScript, react-chessboard, chess.js.

**Spec:** [requirements.md](requirements.md), [design.md](design.md) (D1–D7 referenced below).

## Global Constraints

- Licence stays MIT: no code copied or ported from `lichess-puzzler` (AGPL). Lichess puzzle
  *data* (CC0) is fine.
- Evals are from the user's side, clamped to ±1000 cp; mate stays ±10000 (`MATE_SCORE`).
- Settings (new, in `app/config.py` **and** `docker-compose.yml`'s backend `environment:`):
  `TACTICS_DEPTH=18`, `TACTICS_MAX_PLIES=12`, `TACTICS_GAP_CP=200`, `TACTICS_NO_THEME_GAP_CP=300`,
  `TACTICS_LOST_FLOOR_CP=-300`, `TACTICS_ACCEPT_CP=100`.
- New columns follow the `_add_missing_columns` pattern in `app/db.py`; no Alembic.
- A theme ships only at ≥ 0.90 precision on the puzzle sample; otherwise it is in
  `DISABLED_THEMES`.
- Theme keys (exact): `hanging_piece, fork, pin, skewer, discovered_attack, double_check,
  back_rank_mate, mate, promotion, trapped_piece, removing_defender, deflection, attraction,
  clearance, interference, intermezzo, x_ray_attack, quiet_move` (the last seven added by the
  owner on 2026-11-30, Task 5b).
- Card types (exact): `find` (missed), `spot`, `avoid` (allowed). Outcomes: `missed`, `allowed`,
  `found`.
- `make lint` stays at 0 errors; run the touched test files while iterating, the full suite before
  each commit. Work on a branch, PR against `main`.

## Review Focus

1. **Lines that end the game** — the played move or a line ply mates/stalemates; no position or
   eval follows. Expect: no crash; a mate line is a tactic, stalemate is not. (Tasks 3, 6)
2. **Null evals mid-game** — `eval_cp`/`best_uci` null for some plies (backfilled or engine gave no
   PV). Expect: that ply and its neighbours are skipped, others still found. (Task 3)
3. **Mate-vs-mate gaps** — best is mate in 2, played is mate in 5: still winning. Expect: not a
   candidate (both clamp to the same winning value). (Task 3)
4. **Re-running** — backfill or `process_game` run twice on the same game. Expect: no duplicate
   `tactics` rows or cards; migrated cards untouched. (Task 7)
5. **Promotions and castling in lines** — UCI like `e7e8q`, `e1g1`. Expect: SAN, replay and
   theme rules handle them; `promotion` theme fires on the queening move. (Tasks 4, 5)

---

### Task 1: Data model and migrations

**Files:**
- Modify: `app/models/db_models.py` (new `Tactic`, `ReviewCard.tactic_id`, `AnalyzedGame.tactics_version`, `CARD_SOURCE_COLUMNS`)
- Modify: `app/db.py` (`create_tables`: add columns + `ux_review_cards_tactic`)
- Modify: `app/config.py`, `docker-compose.yml` (settings above)
- Test: `tests/test_tactics_model.py`, `tests/test_migrations.py`

**Interfaces:**
- Produces: `Tactic` (table `tactics`) with columns exactly as design D1: `id, user_id, game_id,
  ply, outcome, fen_before, played_uci, played_san, best_uci, best_san, eval_best_cp,
  eval_played_cp, line (Text JSON), avoid_moves (Text JSON, nullable), themes (Text JSON),
  explanation (Text), blunder_id (nullable FK), detector_version (int), created_at`;
  `UniqueConstraint("game_id", "ply", "outcome")`; `Tactic.cards` relationship.
  `ReviewCard.tactic_id: int | None`; `CARD_SOURCE_COLUMNS["tactic"] = "tactic_id"`;
  `AnalyzedGame.tactics_version: int | None`.

- [ ] **Step 1: Write failing tests**
  - `test_new_tactic_card`: `new_review_card(user_id=u, kind="tactic", card_type="find", step=2, tactic_id=t.id)` persists; `card.item_key == ("tactic", t.id)`.
  - `test_tactic_unique_per_outcome`: second `Tactic` with same `(game_id, ply, outcome)` raises `IntegrityError`; same `(game_id, ply)` with the other outcome is fine.
  - `test_migration_adds_tactic_columns` in `tests/test_migrations.py`: an old-shape DB (no `tactic_id`, no `tactics_version`) after `create_tables()` has both columns and the index `ux_review_cards_tactic`, row counts unchanged.
- [ ] **Step 2: Run** `uv run pytest tests/test_tactics_model.py tests/test_migrations.py -v` → FAIL.
- [ ] **Step 3: Implement** the model, columns, index and settings.
- [ ] **Step 4: Run** the same → PASS; `make lint` clean.
- [ ] **Step 5: Commit** `feat(tactics): data model for tactics and tactic cards`.

### Task 2: Lichess puzzle sample fixture

**Files:**
- Create: `scripts/sample_lichess_puzzles.py`
- Create: `tests/fixtures/lichess_puzzles_sample.csv`

**Interfaces:**
- Produces: CSV with header comment lines (`# Source: database.lichess.org/#puzzles, licence CC0,
  sampled <date>`) then columns `PuzzleId,FEN,Moves,Rating,Themes`, Lichess's own format
  (FEN is *before* the opponent's first move in `Moves`; the solver plays from move 2).

- [ ] **Step 1:** Script takes the path of a downloaded `lichess_db_puzzle.csv.zst` (the user
  downloads it; the script never fetches) and a seed, and writes ~2,000 rows: up to 150 per theme
  key mapped from Lichess names (`hangingPiece→hanging_piece, fork, pin, skewer,
  discoveredAttack→discovered_attack, doubleCheck→double_check, backRankMate→back_rank_mate,
  mateIn1..mateIn5→mate, promotion, trappedPiece→trapped_piece, capturingDefender→removing_defender,
  deflection, attraction, clearance, interference, intermezzo, xRayAttack→x_ray_attack,
  quietMove→quiet_move`)
  plus 300 rows carrying none of them (negatives).
- [ ] **Step 2:** Ask the user to download the file; run the script; check the CSV is < 1 MB and
  has every theme with ≥ 50 rows.
- [ ] **Step 3: Commit** `test(tactics): CC0 Lichess puzzle sample for theme precision`.

### Task 3: Candidate finder (pure)

**Files:**
- Create: `app/services/tactics_service.py`
- Test: `tests/test_tactics_candidates.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Candidate:
      ply: int                 # the user's move, 1-based
      kind: Literal["gap", "found"]
      eval_best_cp: int        # clamped E(p-1)
      eval_played_cp: int      # clamped E(p)
  def clamp_cp(cp: int) -> int   # ±1000, mate (|cp| >= 9000) kept as ±10000
  def find_candidates(positions: list[dict], user_color: str, initial_eval_cp: int | None) -> list[Candidate]
  ```
  Rules exactly as design D2 with the settings `TACTICS_GAP_CP`, `TACTICS_LOST_FLOOR_CP`; `found`
  when opportunity ≥ `TACTICS_GAP_CP` and gap < 50. Gap/opportunity compare clamped values, but
  two mate scores of the same sign count as equal.

- [ ] **Step 1: Write failing tests** (build `positions` lists by hand):
  - `test_missed_while_winning`: E goes +300 → (opp) +800 → (user) +300 ⇒ one `gap` candidate at that ply with `eval_best_cp == 800, eval_played_cp == 300`.
  - `test_small_gap_ignored`: gap 150 ⇒ `[]`.
  - `test_lost_floor`: E(p-1) = -400, gap 500 ⇒ `[]`.
  - `test_found`: E +0 → (opp) +400 → (user plays `best_uci`) +390 ⇒ one `found`.
  - `test_consecutive_miss_kept_once`: same `best_uci` target square missed on two consecutive user moves, both gap ≥ 200 ⇒ only the first.
  - `test_null_evals_skipped` (Review Focus 2): a null `eval_cp` at p-1 or p ⇒ no candidate at p, candidates elsewhere still returned.
  - `test_mate_vs_mate_not_candidate` (Review Focus 3): E(p-1) = 9998, E(p) = 9994 ⇒ `[]`.
  - `test_game_ending_on_user_move` (Review Focus 1): last ply is the user's and is mate ⇒ no crash.
- [ ] **Step 2: Run** `uv run pytest tests/test_tactics_candidates.py -v` → FAIL.
- [ ] **Step 3: Implement** `clamp_cp`, `find_candidates`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(tactics): find tactic candidates from stored evals`.

### Task 4: Theme rules — core themes

**Files:**
- Create: `app/services/tactic_themes.py`
- Test: `tests/test_tactic_themes.py`

**Interfaces:**
- Consumes: `tests/fixtures/lichess_puzzles_sample.csv` (Task 2).
- Produces:
  ```python
  THEMES: tuple[str, ...]          # the 18 keys, in explanation priority order
  DISABLED_THEMES: frozenset[str]
  @dataclass(frozen=True)
  class ThemeHit: theme: str; explanation: str
  def tag(board: chess.Board, line: list[chess.Move], winner: chess.Color) -> list[ThemeHit]
  def material_balance(board: chess.Board, color: chess.Color) -> int   # P1 N3 B3 R5 Q9
  ```
  `board` is the position before `line[0]`; `line[0]` is the winner's first move. Disabled themes
  are never returned. Explanations name the move and pieces in English ("Nf7 forks the king and
  the queen", "Qxd5 takes the undefended knight").

This task implements `hanging_piece, fork, mate, back_rank_mate, promotion`. Definitions as
design D4; `mate` = line ends in checkmate within 5 winner moves and no `back_rank_mate`.

- [ ] **Step 1: Write failing tests**
  - One hand-built FEN + line per theme asserting the theme and its explanation string, e.g.
    `test_fork_explanation`: knight fork of king and queen ⇒ `ThemeHit("fork", "Nf7 forks the king and the queen")`.
  - `test_promotion_line` (Review Focus 5): a line with `e7e8q` ⇒ `promotion`.
  - `test_hanging_piece_excludes_fork`: a capture that is also a fork ⇒ `fork` only.
  - `test_precision[<theme>]` (parametrized over the five): run `tag` on every sample row (board = FEN after `Moves[0]`, winner = side to move, line = remaining moves); precision = hits labelled with that theme / all hits ≥ 0.90, unless the theme is in `DISABLED_THEMES`, in which case assert it is never returned. Print recall.
- [ ] **Step 2: Run** `uv run pytest tests/test_tactic_themes.py -v` → FAIL.
- [ ] **Step 3: Implement** `material_balance`, `tag`, and the five rules (each with its definition in its docstring).
- [ ] **Step 4: Run** → PASS. A theme that can't reach 0.90 goes in `DISABLED_THEMES`; say so in the commit message.
- [ ] **Step 5: Commit** `feat(tactics): theme rules for hanging piece, fork, mates, promotion`.

### Task 5: Theme rules — line themes

**Files:**
- Modify: `app/services/tactic_themes.py`
- Test: `tests/test_tactic_themes.py`

**Interfaces:** same as Task 4; adds `pin, skewer, discovered_attack, double_check,
trapped_piece, removing_defender`.

- [ ] **Step 1: Write failing tests:** one hand-built example per theme with its explanation
  string; `test_castling_in_line` (Review Focus 5): a line containing `e1g1` tags without error;
  extend `test_precision` to the six new themes.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS (same disable rule).
- [ ] **Step 5: Commit** `feat(tactics): theme rules for pins, skewers, discoveries and more`.

### Task 5b: Theme rules — motif themes (added 2026-11-30)

**Files:**
- Modify: `app/services/tactic_themes.py`
- Test: `tests/test_tactic_themes.py`

**Interfaces:** same as Task 4; adds `deflection, attraction, clearance, interference,
intermezzo, x_ray_attack, quiet_move`. They come after the Task 4–5 themes in `THEMES` (so the
explanation names the concrete motif first), and `hanging_piece`'s "no other theme applies"
covers them too.

- [ ] **Step 1: Write failing tests:** one hand-built example per theme with its explanation
  string; extend `test_precision` to the seven new themes.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement** (definitions in docstrings, from the motif's
  meaning, never from `lichess-puzzler`). **Step 4: Run** → PASS; themes below 0.90 go in
  `DISABLED_THEMES` (expected for some of these; say which, with the precision reached).
- [ ] **Step 5: Commit** `feat(tactics): theme rules for deflection, attraction and other motifs`.

### Task 6: Engine deep check

**Files:**
- Create: `app/services/tactics_engine.py`
- Test: `tests/test_tactics_engine.py` (real Stockfish)

**Interfaces:**
- Consumes: `Candidate`, `clamp_cp` (Task 3); `tag`, `material_balance` (Tasks 4–5).
- Produces:
  ```python
  @dataclass
  class LinePly: uci: str; san: str; accepted: list[str] | None   # accepted set on winner plies
  @dataclass
  class TacticFinding:
      outcome: Literal["missed", "allowed", "found"]
      winner: Literal["user", "opponent"]
      start_fen: str               # missed/found: fen_before; allowed: after the played move
      plies: list[LinePly]
      themes: list[str]
      explanation: str
      avoid_moves: list[str] | None   # allowed only
  async def check_candidate(engine, fen_before: str, played_uci: str, best_uci: str,
                            cand: Candidate, user_color: chess.Color) -> list[TacticFinding]
  ```
  Behaviour exactly as design D3: depth `TACTICS_DEPTH`, multipv 3 (5 when all 3 qualify), stop
  when the material settles or at `TACTICS_MAX_PLIES`, material gain ≥ 2 or mate for the winner;
  acceptance within `TACTICS_ACCEPT_CP`; a non-forcing winner step cuts the line there; a `gap`
  candidate with no tactic either way returns one finding with `themes=[]` only if the gap ≥
  `TACTICS_NO_THEME_GAP_CP` (outcome `allowed`, line = the opponent's best reply line).

- [ ] **Step 1: Write failing tests** (fixed FENs):
  - `test_missed_fork_at_plus_three`: user to move, +3, knight fork available, played a quiet move ⇒ one `missed` finding, winner `user`, `"fork" in themes`, `plies[0].accepted == [<fork move>]`.
  - `test_allowed_hanging_knight`: user's move left a knight en prise ⇒ `allowed`, winner `opponent`, `themes == ["hanging_piece"]`, `avoid_moves` contains the engine's best and not the played move.
  - `test_two_winning_moves_both_accepted`: a position where two captures win the same queen ⇒ both in `plies[0].accepted`.
  - `test_positional_drop_no_theme`: a gap ≥ 300 with no material swing in the line ⇒ one finding, `themes == []`; same with gap 250 ⇒ `[]`.
  - `test_line_ending_in_mate` (Review Focus 1): mating line ⇒ last ply is mate, `mate` or `back_rank_mate` in themes, no exception.
- [ ] **Step 2: Run** `uv run pytest tests/test_tactics_engine.py -v` → FAIL.
- [ ] **Step 3: Implement** `check_candidate`.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(tactics): engine deep check for tactic candidates`.

### Task 7: Pipeline, backfill and blunder-card migration

**Files:**
- Modify: `app/services/tactics_service.py` (persistence)
- Create: `app/services/tactics_backfill.py`
- Modify: `app/services/analysis_service.py` (`run_analysis_job`: call after each game's persist; stop creating blunder cards)
- Modify: `app/routes/analysis.py` (start the backfill after the move backfill at the end of a sync)
- Test: `tests/test_tactics_pipeline.py`

**Interfaces:**
- Consumes: Tasks 1, 3, 6.
- Produces:
  ```python
  DETECTOR_VERSION = 1   # in tactics_service
  async def process_game(db: AsyncSession, engine, game: AnalyzedGame) -> int  # tactics written
  async def tactics_backfill(job: AnalysisJob, user_id: int) -> int           # games processed
  ```
  `process_game`: skip if `game.tactics_version == DETECTOR_VERSION`; candidates → findings →
  upsert `Tactic` on `(game_id, ply, outcome)` (update in place on re-tag) → cards: `find` per
  winner step for missed, `spot` per winner step + `avoid` step 0 for allowed, none for found,
  never duplicating existing cards → migrate that game's blunder cards (design D6) → set
  `tactics_version`. `tactics_backfill`: games of the user with `tactics_version` null or older,
  oldest first; a game whose `positions` evals are all null is re-analysed with `analyze_game`
  first (update `positions`, `initial_eval_cp` only); uses `ANALYSIS_CONCURRENCY` engines; commits
  per game; updates `job` progress like `backfill_moves`.

- [ ] **Step 1: Write failing tests**
  - `test_process_game_creates_cards`: fixture game with a missed fork ⇒ one `missed` tactic, `find` cards for steps 0..n-1.
  - `test_process_game_idempotent` (Review Focus 4): run twice ⇒ same row and card counts.
  - `test_migrates_avoid_card`: a `Blunder` with a reviewed avoid card (ease 2.2, interval 6, 2 `ReviewLog` rows) at a ply that becomes `missed` ⇒ same card id now `kind="tactic"`, `card_type="find"`, `blunder_id is None`, SM-2 fields and logs unchanged.
  - `test_missed_punish_card_retired`: its punish card stays `kind="blunder"`, logs intact.
  - `test_blunder_without_tactic_kept`: a `Blunder` the new rules don't flag ⇒ a `Tactic(outcome="allowed", themes=[], blunder_id=b.id)` exists and its cards are re-pointed (`avoid`, `spot`).
  - `test_new_analysis_no_blunder_cards`: after `run_analysis_job` on a fixture game, no `kind="blunder"` card is created; `Blunder` rows still are.
  - `test_backfill_resumes`: interrupt after one game (cancel the task) and rerun ⇒ every game ends with `tactics_version == DETECTOR_VERSION`, no duplicates.
- [ ] **Step 2: Run** `uv run pytest tests/test_tactics_pipeline.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS, then the full suite (`uv run pytest`): blunder tests that assumed new blunder cards are updated to the new behaviour, nothing else changes.
- [ ] **Step 5: Commit** `feat(tactics): tactics pipeline, backfill and blunder card migration`.

### Task 8: Review and stats API

**Files:**
- Modify: `app/routes/reviews.py` (new `GET /reviews/tactic`; queue excludes `kind="blunder"`; `/reviews/stats?kind=tactic`)
- Create: `app/routes/tactics.py` (`GET /tactics/themes`), register in `app/main.py`
- Modify: `app/models/schemas.py`
- Test: `tests/test_tactics_api.py`

**Interfaces:**
- Produces (schemas):
  ```python
  class TacticMove(BaseModel):
      uci: str; san: str; by: Literal["trainee", "other"]; fen_before: str
      card_id: int | None; graded: bool; accepted: list[str] | None
  class TacticPractice(BaseModel):
      tactic_id: int; card_type: Literal["find", "spot", "avoid"]
      trainee_color: Literal["white", "black"]; start_fen: str; moves: list[TacticMove]
      themes: list[str]; explanation: str          # shown after solving
      lichess_game_id: str; move_number: int; opponent: str; played_at: str
  class ThemeStat(BaseModel):
      theme: str | None   # None = "no clear theme"
      missed: int; allowed: int; found: int; miss_rate: float | None
  ```
  `GET /reviews/tactic?extra_new=0` → `TacticPractice | None`: the tactic and card type holding
  the most urgent due card (new items limited by `max_new_per_day`, one item per `(kind, id)` as
  today). For `avoid`: one move, `accepted` = `avoid_moves`. `GET /tactics/themes` →
  `list[ThemeStat]`, themes with ≥ 3 moments only, sorted by `missed + allowed` desc, the
  no-clear-theme row last.

- [ ] **Step 1: Write failing tests**
  - `test_tactic_line_payload`: a missed tactic with 2 winner steps, step 1 due ⇒ `moves` alternates trainee/other, only step 1 `graded`, `accepted` set on trainee moves.
  - `test_avoid_payload`: one move, `accepted == avoid_moves`.
  - `test_no_due_returns_null`; `test_blunder_cards_not_served`: a due `kind="blunder"` card ⇒ not in `/reviews/due` nor `/reviews/tactic`.
  - `test_new_limit_counts_items`: `max_new_per_day=1`, two new tactics ⇒ one served, `extra_new=1` ⇒ the second.
  - `test_themes_min_three`: fork ×3 (2 missed, 1 found), pin ×2 ⇒ only fork, `miss_rate == 0.67` (2 dp).
  - `test_themes_empty_user` ⇒ `[]`.
- [ ] **Step 2: Run** `uv run pytest tests/test_tactics_api.py -v` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS; full suite.
- [ ] **Step 5: Commit** `feat(tactics): tactic review and weak-theme endpoints`.

### Task 9: Tactics tab (frontend)

**Files:**
- Create: `frontend/src/components/TacticsPractice.tsx`, `frontend/src/components/WeakThemes.tsx`
- Modify: `frontend/src/components/LearnView.tsx` (tab `'blunders'` → `'tactics'`, label "Tactics"), `frontend/src/services/api.ts` (`getTacticPractice(extraNew?)`, `getThemeStats()`, types mirroring Task 8), callers of `initialTab="blunders"` (`App.tsx`, `Dashboard.tsx`)
- Delete: the blunder flow in `ReviewPanel.tsx` once nothing imports it

**Interfaces:**
- Consumes: Task 8's endpoints and shapes.

Behaviour (design D7, requirements R3–R4): `BoardWithPanel` with the panel on the right, as
`OpeningPractice`; board oriented to `trainee_color`, starting at `start_fen`; `other` moves
auto-play after 400 ms; on a `graded` move, a move in `accepted` grades good (offer again/good/
easy as line practice does), anything else grades again and shows the right move before
continuing; ungraded trainee moves are played for the user after the same delay; after the last
move show the theme chips (human labels, "No clear theme" for `[]`), `explanation`, and "Your
game vs {opponent}, move {move_number}" linking to Lichess. `WeakThemes` above the board: one row
per `ThemeStat` (theme, missed, allowed, miss rate), hidden when empty. "Review more" as on the
current blunder tab.

- [ ] **Step 1:** Implement the API functions and types; `cd frontend && npm run build` passes.
- [ ] **Step 2:** Implement `TacticsPractice` and `WeakThemes`, switch `LearnView`; build passes.
- [ ] **Step 3:** Run backend + frontend (`make dev`), sign in, open Learn → Tactics in the
  browser; check: a find line with two steps, a wrong move (shows the answer, continues), an avoid
  card accepting a non-engine safe move, the empty state, and the themes list. Screenshot each.
- [ ] **Step 4:** Remove the dead blunder flow from `ReviewPanel.tsx`; build passes.
- [ ] **Step 5: Commit** `feat(tactics): Tactics tab replaces Blunders`.

### Task 10: Ship notes

**Files:** `CLAUDE.md`, `README.md` (if it mentions blunder cards)

- [ ] **Step 1:** CLAUDE.md architecture: add `tactics_service` / `tactics_engine` /
  `tactic_themes` / `tactics_backfill` bullets and the `tactics` table under the data model; note
  that `Blunder` rows feed only the blunder-rate chart now.
- [ ] **Step 2:** Project log entry (PR number, decisions: thresholds, disabled themes if any,
  migration done in the backfill, `found` rows for miss rate).
- [ ] **Step 3:** Before merge: back up the production DB (CLAUDE.md command); the PR description
  says the deploy migrates review cards.
- [ ] **Step 4: Commit** `docs: tactics trainer in CLAUDE.md`.
