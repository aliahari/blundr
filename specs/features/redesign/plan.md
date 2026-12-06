# Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Material 3 look in light and dark with a knight mascot, a Home that starts today's
training, a one-button training session across areas, and a first-run onboarding.

**Architecture:** Four parts, each its own PR and its own implementation session (Sonnet), in
order: 1 Theme, 2 Mascot and landing, 3 Home and `/train`, 4 Onboarding. Material 3 is done with
CSS custom properties generated once from a seed colour, not a component library. The session
reuses the existing players; one new endpoint (`GET /training/plan`) counts what's left today in
ring units. Onboarding adds `users.onboarded_at` and makes a first sync reach tactics early.

**Tech Stack:** React 18 + TypeScript + Vite, Vitest + jsdom, react-chessboard, chess.js;
FastAPI + async SQLAlchemy (SQLite), pytest.

**Spec:** [design.md](design.md) (read it first; its decisions aren't repeated here).

## Global Constraints

- Colours only from tokens: `--md-sys-color-*` (and the extra tokens below). No hex or `rgb()` in
  `.tsx` / `.ts` outside `utils/boardColors.ts` and the generated `styles/tokens.css`.
- Dark tokens on `:root[data-theme="dark"]`, light on `:root` (`[data-theme="light"]`).
- Theme preference in `localStorage` key `blundr.theme`, values `system` | `light` | `dark`,
  default `system`.
- Board: light `#dfe9d8`, dark `#6f9a78`, the same in both themes.
- Fonts: Manrope only (drop Lora from `index.html` and CSS).
- Boards keep `utils/clickToMove.ts` and `utils/promotion.ts`; own highlights go in
  `squareStyles`, never `customSquareStyles` (an existing test checks every board).
- Mascot: `aria-hidden="true"`, never the only carrier of meaning; no wrong-answer pose.
- Schema changes the manual way in `db.create_tables()` (no Alembic); a new setting also goes in
  `docker-compose.yml`'s `environment:` block.
- Each part ends with: `make lint` clean, `uv run pytest` and `cd frontend && npm run build && npm
  test` passing, a CLAUDE.md project-log entry, a PR against `main` with auto-merge on.

## Review Focus

1. Switching the theme while a board or chart is on screen: their colours change at once, without
   a reload (Task 1.3 test).
2. Theme "System" and the OS switches light/dark while the app is open: the app follows (Task 1.1
   test).
3. `done` past the goal (a user who kept going): `todo` is 0, never negative, and `/train` doesn't
   loop on an area with `todo` 0 (Task 3.1 and 3.3 tests).
4. `/train` when nothing at all is due: straight to "Done for today", no empty stage (Task 3.3
   test).
5. Onboarding for an account with no games in the window (sync says no games): step 4 still
   works with search only and says so (Task 4.3 test).

---

# Part 1 — Theme (PR 1)

### Task 1.1: Tokens and the theme switch

**Files:**
- Create: `frontend/scripts/make-theme.mjs`, `frontend/src/styles/tokens.css` (generated, committed),
  `frontend/src/utils/theme.ts`, `frontend/src/utils/theme.test.ts`
- Modify: `frontend/package.json` (devDependency `@material/material-color-utilities`),
  `frontend/index.html` (inline pre-paint script; drop Lora), `frontend/src/main.tsx` (import
  `tokens.css` before `index.css`, call `initTheme()`), `frontend/src/components/SettingsView.tsx`
  (Theme: System / Light / Dark)

**Interfaces:**
- Produces: `type ThemePref = 'system' | 'light' | 'dark'`; `getThemePref(): ThemePref`;
  `setThemePref(p: ThemePref): void` (stores, applies); `resolvedTheme(): 'light' | 'dark'`;
  `initTheme(): () => void` (applies, listens to `prefers-color-scheme` while the pref is
  `system`; returns an unsubscribe); `onThemeChange(cb: (t: 'light'|'dark') => void): () => void`.
  `document.documentElement.dataset.theme` is always `light` or `dark`.
- Produces tokens: every Material 3 scheme role as `--md-sys-color-<role>` (kebab-case:
  `primary`, `on-primary`, `primary-container`, …, `surface-container-lowest` … `-highest`,
  `outline`, `outline-variant`, `error`, …); plus `--md-sys-color-success`, `--md-sys-color-warning`,
  `--ring-openings`, `--ring-tactics`, `--ring-endgames`, `--chart-1` … `--chart-4` per theme;
  `--md-sys-shape-corner-small|medium|large|extra-large|full` = 8px / 12px / 16px / 28px / 999px;
  `--md-sys-elevation-1|2|3`.

- [ ] **Step 1: Write the failing tests** in `theme.test.ts`:
  `default is system and follows the media query` (mock `matchMedia` dark → `dataset.theme ===
  'dark'`); `setThemePref('light') stores and applies` (`localStorage['blundr.theme'] ===
  'light'`, `dataset.theme === 'light'`); `system pref follows an OS change` (fire the mocked
  media query's change → `dataset.theme` flips, `onThemeChange` callback called once);
  `a fixed pref ignores OS changes`; `an unknown stored value reads as system`.
- [ ] **Step 2:** `cd frontend && npx vitest run src/utils/theme.test.ts` → FAIL (module missing).
- [ ] **Step 3: Write `make-theme.mjs`**: `themeFromSourceColor(argbFromHex('#33693f'))`, emit
  `tokens.css` with the light scheme on `:root, :root[data-theme="light"]` and the dark on
  `:root[data-theme="dark"]`; append the hand-picked extra tokens (success, warning, rings,
  charts) checked for AA contrast on each theme's surface. Compare the result with design.md's
  table; if the seed lands far off, adjust the seed, not the output. Run `node
  scripts/make-theme.mjs` and commit its output.
- [ ] **Step 4: Implement `utils/theme.ts`** and the pre-paint script in `index.html` (reads
  `blundr.theme`, sets `data-theme` before the bundle loads, same rule as `resolvedTheme`).
  Settings gets a three-way segmented control calling `setThemePref`.
- [ ] **Step 5:** `npx vitest run src/utils/theme.test.ts` → PASS.
- [ ] **Step 6: Commit** `feat(theme): Material 3 tokens, light and dark, theme switch`.

### Task 1.2: Restyle the app on the tokens

**Files:**
- Modify: `frontend/src/styles/index.css` (all of it), `frontend/src/App.tsx` (nav markup only if
  the active pill needs it)

**Interfaces:**
- Consumes: Task 1.1's tokens.
- Produces CSS classes later parts use: `.btn` with `.btn-filled`, `.btn-tonal`, `.btn-outlined`,
  `.btn-text` (pill-shaped; keep `.btn-primary` / `.btn-secondary` as aliases of filled / tonal
  so untouched markup keeps working); `.card`, `.card-filled`, `.card-outlined`; `.chip`,
  `.chip-selected`; `.type-display-s`, `.type-headline-m`, `.type-title-l`, `.type-title-m`,
  `.type-body-l`, `.type-body-m`, `.type-label-l`; `.icon-chip` (48px tonal container,
  primary-container, corner large).

- [ ] **Step 1:** Replace the `:root` block's old variables with references to tokens, then
  remove each old variable once nothing reads it (`grep -n "var(--primary)" -r frontend/src`
  etc. returns nothing). Nav: top bar on `surface`, tabs as text with an active pill on
  `secondary-container`. Dialogs (promotion, analysis board) on `surface-container-high`, corner
  extra-large. Progress bars as Material linear progress.
- [ ] **Step 2: Verify:** `npm run build` passes; `npm test` passes; in the browser (both
  themes, switched from Settings) Home, a course page, the tactics board, an endgame run,
  Woodpecker, Settings and the analysis board have no unreadable text and no leftover brown/gold.
- [ ] **Step 3: Commit** `feat(theme): restyle every screen on Material tokens`.

### Task 1.3: Colours in components, charts and boards

**Files:**
- Create: `frontend/src/utils/themeColors.ts`, `frontend/src/utils/themeColors.test.ts`,
  `frontend/src/noHexColours.test.ts`
- Modify: `utils/boardColors.ts`, `components/EndgamePlayer.tsx` (drop its own board consts),
  every file `grep -rnE "#[0-9a-fA-F]{6}|rgba?\(" frontend/src --include=*.tsx --include=*.ts`
  lists (HomePage, TacticTeachCard, CourseView, EndgamePlayer, clickToMove, EndgamesPage,
  PositionPanel, TacticLinePlayer, OpeningPractice, LineReview, TacticsStatsPage, TacticRateChart,
  AnalysisBoard, Sparkline, MoveList)

**Interfaces:**
- Produces: `cssVar(name: string): string` (computed value of a custom property on
  `documentElement`); `useThemeColors<K extends string>(names: Record<K, string>): Record<K,
  string>` (re-reads on `onThemeChange`). `BOARD_LIGHT = '#dfe9d8'`, `BOARD_DARK = '#6f9a78'`;
  square highlight colours (move, selection, right, wrong, also-good) as exported consts in
  `boardColors.ts`, chosen to read on the sage squares.

- [ ] **Step 1: Write the failing tests:** `themeColors.test.ts`: `useThemeColors re-renders on
  theme change` (set `--md-sys-color-primary` per `data-theme` in a test style element, render a
  component showing the value, `setThemePref('dark')` → new value shown). `noHexColours.test.ts`:
  reads every `src/**/*.{ts,tsx}` except `utils/boardColors.ts` and `*.test.*`, asserts no match
  for `/#[0-9a-fA-F]{6}\b|rgba?\(/` (list offenders in the failure message).
- [ ] **Step 2:** `npx vitest run src/utils/themeColors.test.ts src/noHexColours.test.ts` → FAIL.
- [ ] **Step 3:** Implement `themeColors.ts`; replace every listed colour with a token (charts
  get theirs through `useThemeColors({ bar: '--chart-1', line: '--chart-2' })` etc.; inline
  styles use `var(--…)` strings); board colours and highlights from `boardColors.ts`.
- [ ] **Step 4:** Both tests PASS; `npm test` passes (the click-to-move styles test included).
- [ ] **Step 5: Commit** `feat(theme): components, charts and boards read theme colours`.

### Task 1.4: Logo, favicon and icons

**Files:**
- Create: `frontend/src/components/Logo.tsx`, `frontend/public/favicon.svg`,
  `frontend/public/icon-192.png`, `frontend/public/icon-512.png`, `frontend/public/apple-touch-icon.png`,
  `frontend/src/components/icons.test.tsx`
- Modify: `frontend/src/components/icons.tsx`, `frontend/index.html` (icons; drop `/vite.svg`),
  `frontend/src/App.tsx` (Logo in the top bar; icon beside each nav label)

**Interfaces:**
- Produces: `<Logo size?: number, wordmark?: boolean />` (badge: rounded square on
  `--md-sys-color-primary`, knight on `--md-sys-color-on-primary`; wordmark "Blundr" in
  `on-surface`). Icons, all `({ size = 24 }: IconProps)`, filled, `currentColor`: `IconHome`,
  `IconOpenings`, `IconTactics`, `IconEndgames`, `IconStrategy`, `IconWoodpecker`, `IconTrain`,
  `IconProgress`. Existing icons stay.

- [ ] **Step 1: Write the failing test** `icons.test.tsx`: each of the eight new icons renders
  an `svg` with `fill` or `stroke` `currentColor` and the given `size` as width/height.
- [ ] **Step 2:** `npx vitest run src/components/icons.test.tsx` → FAIL.
- [ ] **Step 3:** Draw the icons (shapes per design.md, the mockup's are a starting point) and
  the Logo; export the badge as `favicon.svg` and the PNGs once (any local tool; commit the
  files, no build step).
- [ ] **Step 4:** Test PASS; `npm run build` passes.
- [ ] **Step 5: Docs and PR:** CLAUDE.md log entry (theme tokens, `blundr.theme`, the no-hex
  test); `make lint`, `uv run pytest`, `npm test`; commit `feat(theme): knight logo, favicon,
  area icons`; PR "Redesign 1/4: Material theme, light and dark".

---

# Part 2 — Mascot and landing page (PR 2)

### Task 2.1: The knight

**Files:**
- Create: `frontend/src/components/mascot/Knight.tsx`, `frontend/src/components/mascot/Knight.test.tsx`
- Modify: `frontend/src/components/TacticTeachCard.tsx`, `frontend/src/components/ExplanationPanel.tsx`
  (pointing knight beside the text, `size` 56, hidden under 600px width)

**Interfaces:**
- Produces: `type KnightPose = 'waving' | 'thinking' | 'pointing' | 'celebrating' | 'asleep'`;
  `<Knight pose: KnightPose, size?: number (default 120), className?: string />`. Colours from
  tokens only (body a mid green token, mane `--md-sys-color-primary-container` /
  `on-primary-container`, base `--md-sys-color-secondary-container`); the cheek and confetti may
  use `--md-sys-color-tertiary*`. One file per pose is fine (`mascot/poses/*.tsx`); a
  professional drawing must be able to replace them behind the same `Knight` props.

- [ ] **Step 1: Write the failing test:** for each pose, `render(<Knight pose={p} />)` gives one
  `svg` with `aria-hidden="true"` and `width` 120; `size={40}` sets width 40.
- [ ] **Step 2:** `npx vitest run src/components/mascot` → FAIL.
- [ ] **Step 3:** Draw the five poses (style "soft", as approved: round head facing left, big
  eye, rosy cheek, hoof; thinking has a "♟?" bubble, celebrating closed happy eye and confetti,
  asleep closed eye and "z z Z"). Add the pointing knight to the two panels.
- [ ] **Step 4:** PASS; existing TacticTeachCard tests pass.
- [ ] **Step 5: Commit** `feat(mascot): the knight in five poses`.

### Task 2.2: Landing page

**Files:**
- Modify: `frontend/src/components/LandingPage.tsx`, its CSS in `index.css`
- Create: `frontend/src/components/LandingPage.test.tsx`

**Interfaces:**
- Consumes: `Knight`, `Logo`, the area icons.

- [ ] **Step 1: Write the failing test:** renders headings "Openings", "Tactics", "Endgames",
  "Strategy"; Strategy's card contains "coming soon"; text includes "your own games"; one link to
  `LICHESS_SIGN_IN_URL` named "Sign in with Lichess"; the "never posts or plays for you" note;
  a `signInError` prop is shown with `role="alert"`; the word "Anki" is absent.
- [ ] **Step 2:** `npx vitest run src/components/LandingPage.test.tsx` → FAIL.
- [ ] **Step 3:** Rewrite: hero (Logo, waving Knight, tagline, sub-line that everything is
  trained from your own games, sign-in button, note), then the four area cards (icon chip, name,
  one line each).
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat(landing): four areas, the knight, your own games`.

### Task 2.3: Course cards with a mini board

**Files:**
- Modify: `app/models/schemas.py` (`CourseOut.entry_fen: str`), `app/routes/courses.py`
  (`_course_out` fills it), `tests/test_courses_api.py`, `frontend/src/types/index.ts`,
  the course list in `frontend/src/pages/OpeningsPage.tsx` (and `OpeningPicker.tsx` where it
  lists started courses)
- Create: `frontend/src/components/MiniBoard.tsx`

**Interfaces:**
- Produces: `CourseOut.entry_fen` = FEN after `spine_uci.split()[:entry_ply]`, from the start
  position. `<MiniBoard fen: string, orientation: 'white' | 'black', size?: number (default 96) />`:
  static (no moves, no click handlers), sage squares from `boardColors.ts`.

- [ ] **Step 1: Write the failing test** in `tests/test_courses_api.py`:
  `test_course_out_has_entry_fen`: start a course on a known line (as the file's other tests
  do); `GET /api/courses?color=white` → that course's `entry_fen` equals
  `chess.Board()` after pushing the line's first `entry_ply` moves, `.fen()`.
- [ ] **Step 2:** `uv run pytest tests/test_courses_api.py::test_course_out_has_entry_fen -v` → FAIL.
- [ ] **Step 3:** Implement; course cards show MiniBoard (oriented to the course colour), name,
  progress, due badge, and a small Knight (`waving`, size 48) at the card's edge.
- [ ] **Step 4:** PASS; `npm run build` passes.
- [ ] **Step 5: Docs and PR:** CLAUDE.md log entry; full checks; commit `feat(openings): course
  cards with the opening's board`; PR "Redesign 2/4: the knight and the landing page".

---

# Part 3 — Home and the training session (PR 3)

### Task 3.1: `GET /training/plan`

**Files:**
- Modify: `app/routes/training.py`, `app/models/schemas.py`
- Create: `tests/test_training_plan.py`

**Interfaces:**
- Produces: `PlanArea(area: str, done: int, goal: int, due: int, todo: int)`;
  `GET /api/training/plan -> list[PlanArea]` in `RING_AREAS` order.
  - `done`, `goal`: as `/training/today` (share the code).
  - `due`, openings: variations with a due card, summed over the user's courses, by the rule of
    `courses._due_variations` (move it to `services/course_service.py` if importing it from the
    route would loop).
  - `due`, tactics: distinct `tactic_id`s in `reviews._due_card_list(db, user, 1000, ["tactic"], 0)`.
  - `due`, endgames: distinct `endgame_id`s in `_due_card_list(db, user, ENDGAME_DUE_MAX, ["endgame"], 0)`.
  - `todo = min(max(goal - done, 0), due)`.

- [ ] **Step 1: Write the failing tests** (helpers from `tests/helpers.py`; tactics and endgame
  rows as `tests/test_tactics_api.py` and `tests/test_endgame_review_api.py` build them):
  - `test_plan_new_user`: `[{openings,0,5,0,0},{tactics,0,10,0,0},{endgames,0,3,0,0}]`.
  - `test_plan_counts_due_tactics`: 3 due tactic items (one with two cards) → tactics `due == 3`,
    `todo == 3`.
  - `test_plan_todo_capped_by_goal`: goal_tactics 2, 3 due → `todo == 2`.
  - `test_plan_done_past_goal`: goal 2, post 3 tactic runs (`POST /training/runs`), 3 due →
    `todo == 0` (never negative).
  - `test_plan_counts_due_variations`: a course with two variations, cards on both due → openings
    `due == 2`.
  - `test_plan_counts_due_endgames`: one due endgame card → endgames `due == 1`.
- [ ] **Step 2:** `uv run pytest tests/test_training_plan.py -v` → FAIL (404).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** PASS; `uv run pytest tests/test_training_rings.py` still passes.
- [ ] **Step 5: Commit** `feat(training): today's plan per area, in ring units`.

### Task 3.2: The new Home

**Files:**
- Modify: `frontend/src/pages/HomePage.tsx`, `frontend/src/services/api.ts`
  (`getTrainingPlan(): Promise<PlanArea[]>`), `frontend/src/types/index.ts`
- Create: `frontend/src/components/NextUpCard.tsx`, `frontend/src/utils/trainSession.ts` (the
  estimate only; Task 3.3 adds the rest), `frontend/src/pages/HomePage.test.tsx`

**Interfaces:**
- Produces: `type PlanArea = { area: 'openings'|'tactics'|'endgames'; done: number; goal: number;
  due: number; todo: number }`; `estimateMinutes(plan: PlanArea[]): number` = round up of
  Σ todo × (40 s openings, 30 s tactics, 90 s endgames) / 60, at least 1 when any todo.
- `NextUpCard` states: `train` (any `todo` > 0): "Next up: today's training", "4 openings · 12
  tactics · 2 endgames · about N min" (areas with todo 0 left out), filled button "Start
  training" → `/train`. `done` (all todo 0, all goals met or nothing due, at least one game
  analysed): celebrating Knight when every ring is closed, asleep Knight otherwise; "Done for
  today"; links "Woodpecker" (`/tactics/woodpecker`) and "Learn a new variation"
  (`/openings`). `first-sync` (no games analysed yet, `overview.games_analyzed === 0`): thinking
  Knight and the sync progress.

- [ ] **Step 1: Write the failing tests** (mock `services/api`): `shows Start training with the
  plan` (plan todo 4/12/2 → link to `/train`, text "4 openings · 12 tactics · 2 endgames");
  `leaves out areas with nothing to do`; `done for today when nothing is left` (all todo 0 →
  "Done for today", no Start link); `first sync shows the knight thinking` (games_analyzed 0,
  sync running → progress text, no Start link); `estimateMinutes` cases (4/12/2 → 12; all 0 → 0).
- [ ] **Step 2:** `npx vitest run src/pages/HomePage.test.tsx` → FAIL.
- [ ] **Step 3:** Rebuild Home in design.md's order: greeting + rings, NextUpCard, three area
  cards (icon chip, name, `due` "due", ring `done/goal`, link to the area), then a "Your
  progress" section with the existing stat tiles and charts and the quiet sync line. The
  per-kind `getReviewStats` calls for due counts go (the plan replaces them).
- [ ] **Step 4:** PASS. **Step 5: Commit** `feat(home): next up, area cards, progress below`.

### Task 3.3: `/train`

**Files:**
- Create: `frontend/src/pages/TrainPage.tsx`, `frontend/src/utils/trainSession.test.ts`,
  `frontend/src/components/EndgameQueue.tsx` (the endgame Train loop moved out of
  `EndgamesPage.tsx`, which then uses it too)
- Modify: `frontend/src/utils/trainSession.ts`, `frontend/src/App.tsx` (route `/train`),
  `frontend/src/components/OpeningPractice.tsx`, `frontend/src/components/TacticsPractice.tsx`
  (optional `onRunDone?: () => void`, called right after each run is posted)

**Interfaces:**
- Consumes: `getTrainingPlan()`, `PlanArea`.
- Produces: `type Area = PlanArea['area']`; `const STAGES: Area[] = ['openings', 'tactics', 'endgames']`;
  `nextStage(plan: PlanArea[], keepGoing: boolean, from?: Area): Area | null` — the first area at
  or after `from` in `STAGES` with `todo > 0` (or `due > 0` when `keepGoing`); `null` = done.
  `<EndgameQueue onRunDone?: () => void />`.
- TrainPage states: `stage` (a player for the area; after each `onRunDone` re-read the plan; when
  the area's `todo` (or `due` in keep-going) hits 0 → `between`), `between` ("Openings done ✓ ·
  next: 10 tactics", with the celebrating Knight when that area's ring just closed; Continue /
  Stop for today → Home), `done` (celebrating Knight, the rings,
  "Keep going" while any `due > 0`, else only "Back to Home"). On load it starts at
  `nextStage(plan, false)`. A plan fetch error shows the error with Retry and Stop.

- [ ] **Step 1: Write the failing tests** `trainSession.test.ts`: `starts at the first area with
  todo`; `skips an area with todo 0`; `null when nothing is left` (all todo 0 → null); `done past
  goal is skipped` (todo 0, due 5 → skipped unless keepGoing); `keep going uses due`;
  `from moves past the current area`.
- [ ] **Step 2:** `npx vitest run src/utils/trainSession.test.ts` → FAIL.
- [ ] **Step 3:** Implement `nextStage`, `EndgameQueue`, the `onRunDone` props and TrainPage.
- [ ] **Step 4:** PASS; existing OpeningPractice, TacticsPractice and EndgamesPage tests pass.
- [ ] **Step 5: Verify in the browser:** a local account with due items in two areas runs
  stage → between → stage → done; leaving and coming back resumes at the first open area.
- [ ] **Step 6: Docs and PR:** CLAUDE.md log entry (`/training/plan`, `/train`); full checks;
  commit `feat(train): one session across areas`; PR "Redesign 3/4: Home and today's training".

---

# Part 4 — Onboarding (PR 4; schema change: back up the production DB before deploy)

### Task 4.1: `onboarded_at`

**Files:**
- Modify: `app/models/db_models.py` (`User.onboarded_at: Mapped[datetime | None]`), `app/db.py`
  (add the column; in the same step set it to now for every existing user, only when the column
  is being added), `app/models/schemas.py` (`UserResponse.onboarded: bool`), `app/routes/auth.py`
  (`/me` fills it), `app/routes/training.py` or a new `app/routes/onboarding.py` registered in
  `main.py`
- Create: `tests/test_onboarding.py`; a case in `tests/test_migrations.py`

**Interfaces:**
- Produces: `POST /api/onboarding/done` → 204, sets `onboarded_at` if NULL (idempotent);
  `GET /api/auth/me` → `onboarded: bool`.

- [ ] **Step 1: Write the failing tests:** `test_new_user_not_onboarded` (`make_user` →
  `/auth/me` `onboarded` false); `test_done_marks_onboarded` (post → true; post again → 204,
  timestamp unchanged); `test_migration_marks_existing_users` (old schema without the column
  plus one user → `create_tables()` → that user's `onboarded_at` not NULL; a second
  `create_tables()` changes nothing), in the style of `tests/test_migrations.py`.
- [ ] **Step 2:** `uv run pytest tests/test_onboarding.py tests/test_migrations.py -v` → FAIL.
- [ ] **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5: Commit** `feat(onboarding): onboarded flag, existing users marked`.

### Task 4.2: A first sync that reaches tactics early

**Files:**
- Modify: `app/routes/analysis.py` (`sync_games`, `_start_sync_task`),
  `app/services/analysis_service.py` (`run_analysis_job`), `app/services/tactics_backfill.py`
  (`tactics_backfill`, `start_tactics_backfill`), `app/config.py` and `docker-compose.yml`
  (`FIRST_SYNC_DAYS: int = 365`, `FIRST_SYNC_TACTICS_AFTER: int = 10`)
- Create: `tests/test_first_sync.py`

**Interfaces:**
- A first sync is one where `user.last_synced_at is None`: the window is `FIRST_SYNC_DAYS` back
  (not `sync_days_back`), still at most 100 games, newest first.
- `run_analysis_job(..., workers: int | None = None)` (None = `ANALYSIS_CONCURRENCY`).
- `tactics_backfill(job, user_id, workers: int | None = None, newest_first: bool = False)`;
  `start_tactics_backfill(jobs, user_id, workers=None, newest_first=False)`.
- `early_tactics_due(job: AnalysisJob, tactics: TacticsJob | None) -> bool` (pure): true while
  the analysis runs, `job.games_done >= FIRST_SYNC_TACTICS_AFTER`, and no tactics job is running.
- On a first sync `_start_sync_task` runs the analysis with `ANALYSIS_CONCURRENCY - 1` workers
  (at least 1) and a watcher (every 5 s) that starts `start_tactics_backfill(...,
  workers=1, newest_first=True)` whenever `early_tactics_due`. After the analysis and move
  backfill, it awaits a running tactics job before starting the normal full backfill (so no game
  is left unchecked). Engine processes stay ≤ `ANALYSIS_CONCURRENCY`.

- [ ] **Step 1: Write the failing tests:** `test_first_sync_window` (stub
  `lichess.get_user_games`, capture `since`: a user with `last_synced_at` NULL → `since == today
  - 365 days`; set `last_synced_at` 2 days ago and force → `today - sync_days_back`);
  `test_early_tactics_due` (cases: running & 10 done & no job → true; 9 done → false; job
  running → false; analysis done → false); `test_backfill_newest_first` (three analysed games,
  stub `_process_one` recording ids → newest `played_at` first when `newest_first`, oldest
  first otherwise).
- [ ] **Step 2:** `uv run pytest tests/test_first_sync.py -v` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** PASS; `uv run pytest tests/test_move_backfill.py tests/test_endgame_backfill.py`
  still pass.
- [ ] **Step 5: Verify by hand:** a fresh local account with ~100 games: first tactics in
  `/analysis/status` (`tactics_done > 0`) within about 2 minutes of the sync starting. Note the
  time in the PR.
- [ ] **Step 6: Commit** `feat(sync): first sync goes further back and finds tactics early`.

### Task 4.3: `/welcome`

**Files:**
- Create: `frontend/src/pages/WelcomePage.tsx`, `frontend/src/pages/WelcomePage.test.tsx`,
  `frontend/src/utils/goals.ts`, `frontend/src/utils/goals.test.ts`
- Modify: `frontend/src/App.tsx` (route `/welcome`; a signed-in user with `onboarded` false is
  sent there from `/`), `frontend/src/services/api.ts` (`finishOnboarding()`), `frontend/src/types/index.ts`

**Interfaces:**
- Consumes: `startSync`, `getAnalysisStatus`, `updateSettings`, `getSuggestedOpenings`,
  `searchOpenings`, `startCourse`, `getTrainingPlan`, `Knight`, `Logo`.
- Produces: `goalsForMinutes(m: 5 | 10 | 20): { goal_openings: number; goal_tactics: number;
  goal_endgames: number }` = 5 → 3 / 5 / 1, 10 → 5 / 10 / 3, 20 → 10 / 20 / 5.
- Steps as design.md: 1 Welcome (waving), 2 Your games (chips for the five
  `SYNC_GAME_TYPES`, current `sync_game_types` pre-selected; Continue = `updateSettings` then
  `startSync(false)`), 3 Your daily time (5 / 10 / 20, default 10 → `updateSettings(goalsForMinutes)`),
  4 While I look (thinking Knight; status polled every 2.5 s; suggestions for White and Black
  refreshed every 15 s while the sync runs; search; one pick per colour → `startCourse`), 5 Ready
  (`tactics` plan `due > 0` → "Your first lesson" → `/tactics`; else a picked course →
  "Start your opening course" → its Learn page; else "Go to Home"). Skip on every step and
  finishing both call `finishOnboarding()` then go on. `refreshUser` after it so `/` stops
  redirecting.

- [ ] **Step 1: Write the failing tests:** `goals.test.ts` (the three mappings).
  `WelcomePage.test.tsx` (mock api): `skip on step 1 finishes and leaves` (finishOnboarding
  called once, navigates to `/`); `continue on step 2 saves game types then starts the sync`
  (call order); `step 3 writes the goals`; `step 4 with no games offers search only` (status
  `done` with `games_total` 0, suggestions `[]` → text says no games were found and the search
  box is there); `step 5 offers the first lesson when a tactic is due`.
- [ ] **Step 2:** `npx vitest run src/pages/WelcomePage.test.tsx src/utils/goals.test.ts` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** PASS; `npm test` passes.
- [ ] **Step 5: Verify in the browser** with a fresh local account (sign in with Lichess against
  the dev server): every step, Skip at step 1 and at step 4, and a reload mid-flow (back to step
  1, sync not started twice).
- [ ] **Step 6: Docs and PR:** CLAUDE.md log entry (schema change, back up before deploy;
  first-sync settings); `specs/roadmap.md` gets a "Redesign (2026-12-06)" section linking
  design.md, marked shipped; full checks; commit `feat(onboarding): welcome flow`; PR "Redesign
  4/4: onboarding".
