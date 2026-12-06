# Redesign: Material look, Home that says what to train, onboarding

Agreed with the owner on 2026-12-06 in a design conversation, with mockups. This file is the
requirements and the design; the implementation plan is `plan.md` beside it.

## Why

Blundr has grown four training areas (openings, tactics, endgames, Woodpecker), but the app
doesn't say what it offers or what to do next. Home is a stats dashboard; a new user lands on
it after signing in, a sync starts silently, and the charts stay empty for minutes with no
hint of what to do. The landing page still talks about an "Anki deck" and leaves out openings
and endgames. The look is one dark, gold-on-brown theme.

The owner's own read (no user reports): it's an educational platform, so it must be clear what
it teaches, and intuitive to use. On a normal day the user wants Blundr to **tell them what to
train**.

## Goals

1. **Home tells you what to train.** One button starts today's training; everything else comes
   after it.
2. **One training session across areas** (`/train`): openings, then tactics, then endgames, up to
   the day's goals, one area after another.
3. **Onboarding** on the first sign-in: what Blundr does, a few settings, something useful to do
   while the games are analysed, and the first lesson.
4. **A Material 3 look** with **light and dark themes**, board green, a knight logo, an icon per
   area, and a **mascot** (a friendly knight) used across the app.
5. **A landing page** that names the four areas and says that everything comes from your own games.

## Non-goals

- No new kind of training, and no change to how items are graded or scheduled (FSRS stays).
- The area pages (`/openings`, `/tactics`, `/endgames`) keep their flows; they're restyled, not
  redesigned. They remain the way to train one area on purpose.
- No component library (see Approaches).
- No server-stored theme preference (browser only).

## Anti-goals (a failure even if it works)

- Home that still leads with charts, or a "Start" that makes the user choose an area first.
- An onboarding that blocks: every step can be skipped, and Home works without it.
- A mascot that nags: no sad knight after every wrong move (the boards already show red).
- Two themes where one is an afterthought: every screen, board highlight and chart must be
  readable in both.
- Making the app look like a generic Google app (the owner rejected the baseline purple).

## Approaches considered

- **A. Material 3 design tokens in our own CSS** (chosen). Generate the light and dark palettes
  once from a seed with `@material/material-color-utilities`, write them as CSS custom
  properties named after Material's colour roles, add Material's type scale, shapes and
  elevation, and restyle our own components. No UI library; the boards, charts and players keep
  their code.
- **B. MUI.** Polished components, but Material 2 at heart (Material 3 only partly), a large
  dependency with its own styling system, and every page's markup rewritten.
- **C. Google's `@material/web`.** The most faithful Material 3, but in maintenance mode, and web
  components sit awkwardly in React 18.

The owner picked A.

## Decisions

### Visual system

**Palette.** Material 3, seeded from board green. Generate the tonal palettes with
`@material/material-color-utilities` (a dev dependency used by a one-off script,
`frontend/scripts/make-theme.mjs`, whose output is committed; the library is not shipped). The
mockups the owner approved used these roles, and the generated values should land close to them:

| Role | Dark | Light |
|---|---|---|
| background / surface | `#0f1510` | `#f6fbf3` |
| surface-container | `#1b211c` | `#eaefe7` |
| on-surface | `#dfe4dc` | `#171d18` |
| on-surface-variant | `#c0c9bf` | `#414941` |
| primary | `#9dd3a8` | `#33693f` |
| on-primary | `#00391a` | `#ffffff` |
| primary-container | `#1b5130` | `#b5f1c1` |
| on-primary-container | `#b8f0c3` | `#00210c` |
| secondary-container | `#3a4b3d` | `#d2e8d4` |
| outline-variant | `#414941` | `#c0c9bf` |

Plus error roles, and the full surface-container ladder (lowest … highest) from the generator.

**Tokens.** CSS custom properties `--md-sys-color-*` on `:root` (light) and
`:root[data-theme="dark"]` (dark), plus `--md-sys-shape-corner-*` (small 8px, medium 12px,
large 16px, extra-large 28px, full) and `--md-sys-elevation-*`. The old variables (`--primary`,
`--surface`, `--text`, …) are removed once nothing reads them; no screen keeps its own colour.
"Success", "warning", the ring colours (`--ring-*`) and chart series colours become extra tokens
with a value per theme, chosen to pass contrast on both backgrounds.

**Type.** Manrope everywhere (Lora goes), on Material's type scale (display, headline, title,
body, label) as CSS classes or variables.

**Shapes and components.** Material 3 patterns built in our CSS: filled / tonal / outlined /
text buttons (pill-shaped), cards (filled and outlined, 12–16px corners), assist and filter
chips, the navigation bar with an active pill (as in the mockup), dialogs (the promotion and
analysis modals), linear progress, and snackbars where we show transient errors. No ripple
effect required.

**Theme switch.** By default the theme follows the system (`prefers-color-scheme`). Settings gets
"Theme: System / Light / Dark", saved in `localStorage` (`blundr.theme`). The choice is applied
before the first paint (a small inline script in `index.html`) so there is no flash.

**Board.** Sage, the same in both themes: light squares `#dfe9d8`, dark squares `#6f9a78`, in
`utils/boardColors.ts` (the only place board colours live; `EndgamePlayer.tsx` currently has its
own copy, which goes). Move, selection, right/wrong and also-good highlights are re-checked on
the new squares and stay readable.

**Logo.** A knight in a rounded green square, next to the wordmark "Blundr". The badge alone is
the favicon and app icon (SVG favicon plus PNG sizes). Colours: dark theme badge `#9dd3a8` with
knight `#00391a`; light theme badge `#33693f` with a white knight.

**Icons.** A filled, rounded icon for each part of the app, in `components/icons.tsx`, shown in a
tonal container (primary-container) on Home's area cards and page headers, and plain in the
navigation: Home, Openings (a branching line), Tactics (lightning), Endgames (flag), Strategy
(compass), Woodpecker (a clock with a return arrow), Train (play), Progress (bars). The mockup's
shapes are a starting point; the builder may refine them. No icon font is loaded.

### The mascot

A friendly knight (style "soft": round shapes, one big eye, a rosy cheek, a hoof), in the
theme's greens. Five poses, each an SVG React component (`components/mascot/`), drawn in vector
by us now and replaceable by a professional drawing later without code changes (same component
names and props: `size`, and colours from theme tokens):

| Pose | Where |
|---|---|
| Waving | landing page; onboarding's first step |
| Thinking (a "♟?" bubble) | while games are analysed (onboarding, Home's sync) |
| Pointing | beside explanations and tips (course explanations, tactic teach card) |
| Celebrating (confetti) | "Done for today"; when a ring closes |
| Asleep (Zzz) | nothing due today; empty states |

No wrong-answer pose. The mascot is decoration: `aria-hidden`, never the only carrier of
meaning.

**Course cards.** Each course shows a small sage board with the opening's position (the course's
entry point) and the knight beside it, so every course looks different without a drawing per
course.

### Home

Order, top to bottom:

1. A greeting with the user's name, and the rings (as today).
2. **"Next up" card** (primary-container): what today's session holds ("4 openings · 12 tactics ·
   2 endgames · about 10 min") and a filled **Start training** button that opens `/train`.
   - Nothing left today (all rings closed, or nothing due): the celebrating or asleep knight,
     "Done for today", and links to Woodpecker and to learning a new opening variation.
   - Before any games are analysed: the thinking knight and the sync's progress instead.
3. **Area cards**: Openings, Tactics, Endgames, each with its icon, due count and ring progress,
   linking to the area page.
4. **Progress**: the existing charts and stat tiles, below, smaller. The sync line moves here
   (quiet, with Sync now), except during a first sync.

**Where the counts come from** (settled after the builder check): a new endpoint
`GET /training/plan` → `[{area, done, goal, due, todo}]` for `RING_AREAS`, all in **ring units**
(what one training run is): opening *variations* with at least one due card (the lines
`/reviews/line` would serve, across all courses), tactic *items* the tactics queue would serve
today (teach-first and `max_new_per_day` included), endgame *cards* due. `todo = min(max(goal -
done, 0), due)`: what's left of today's goal. The Next up card shows `todo` per area; the area
cards show `due`. Home's current per-kind `/reviews/stats` calls for "due" are replaced by it.

The "about N min" estimate is a fixed per-item guess over `todo` (builder's call; e.g. 40 s an
opening variation, 30 s a tactic, 90 s an endgame run).

### The training session (`/train`)

- **Stages:** Openings → Tactics → Endgames, one area at a time. Each stage runs until its ring
  closes (runs today ≥ goal) or nothing more is due, both read from `GET /training/plan` in the
  same units as the ring; an area whose `todo` is 0 is skipped.
  Openings first as a warm-up of known lines; endgames last because a run takes longest.
- **Players reused unchanged** in behaviour: `OpeningPractice` (no `courseId`: all courses),
  `TacticsPractice`, and the endgame player as on `EndgamesPage`. They already post training
  runs; the session needs to know when an item finished (an optional callback prop, or
  re-reading `GET /training/today`, builder's call) to decide when a stage is done.
- **Between stages:** a short screen, "Openings done ✓ · next: 10 tactics", with Continue and
  Stop for today.
- **End:** "Done for today" with the closed rings and the celebrating knight, and **Keep going**,
  which runs the stages again past the goals while anything is due.
- **Leaving midway** loses nothing (rings count each finished item). Coming back to `/train`
  starts from the first stage whose ring isn't closed.
- Its own route so it can be reloaded and bookmarked. The navigation gets a "Train" entry or the
  Start button is enough (builder's call; the area pages stay in the navigation).

### Onboarding

Shown once, on the first sign-in, as its own route (`/welcome`) that Home redirects to while the
user isn't onboarded. Every step has Skip, which ends onboarding; skipping or finishing marks the
user onboarded on the server (`POST /onboarding/done` or a settings field, builder's call), so it
never comes back on another device. A user who closes the tab without finishing or skipping sees
`/welcome` again from step 1 next time (no step state is saved); the steps must cope with a sync
already running or done. Skipping before step 2 leaves the sync to Home, which starts it on load
as today.

1. **Welcome.** The waving knight, one line ("I'll find the mistakes in your games and turn them
   into training"), and three short lines: openings, tactics, endgames, all from your own games.
2. **Your games.** Which time controls you play (chips: bullet, blitz, rapid, classical,
   correspondence; pre-selected from the user's Lichess profile if easy, else the current
   defaults). Continue saves `sync_game_types` and starts the first sync.
3. **Your daily time.** 5 / 10 / 20 minutes, which sets the three ring goals (10 minutes = today's
   defaults: 5 openings, 10 tactics, 3 endgames; the others scale, builder's call). The minutes
   aren't stored: the choice only writes the three `goal_*` values, once, here. Editable later in
   Settings; an existing user's goals are never touched.
4. **While I look at your games.** The thinking knight and live progress ("34 / 100 games · 6
   tactics found"). Meanwhile: pick a first opening course for White and for Black, from
   `GET /courses/suggested` (it needs analysed games, so it fills in as games finish; refresh it
   while the sync runs) or by search. Optional. A pick creates the course right away, exactly as
   on the colour page today (its explanation queue and daily cap are unchanged).
5. **Ready.** When the first tactic exists: "Your first lesson" opens it (the teach-first card).
   If none yet: "Start your opening course" (if one was picked), else Home, which says when
   tactics are in.

**First tactics within a couple of minutes.** Today the tactics check starts only after the whole
sync and its move backfill (~8 minutes for ~50 games locally). For a first sync, the newest
games are analysed first (Lichess exports newest first) and the tactics check must not wait for
the whole sync: e.g. start it after the first 20 games, or check each game as it finishes.
Builder's call, with the constraint that the first tactics appear within about 2 minutes of
step 2 for a typical account. The tactics check may run while the analysis is still running; keep
the Stockfish processes a user's first sync uses at no more than today's (`ANALYSIS_CONCURRENCY`
plus the tactics job's one), e.g. by giving one analysis worker's slot to the early tactics check.
The 2 minutes is a target checked by hand on a fresh local account, not an automated test.

*As built (2026-12-06):* no early start was needed. The analysis already checks each new game for
tactics as it finishes, newest first; a first tactic appeared 22 s into a 100-game first sync. A
second tactics job beside it would have checked in-flight games twice.

**First import size.** `sync_days_back` defaults to 7, which can mean very few games for a new
user. The onboarding's first sync imports the newest games up to `DEFAULT_MAX_GAMES` (100)
regardless of days back (builder's call how; the setting itself stays for later syncs).

**Existing users** are marked onboarded by the migration, so they never see it.

### Landing page

The waving knight, the tagline, and the four areas (Openings, Tactics, Endgames, Strategy marked
"coming soon"), each with its icon and one line, under one message: everything is trained from
your own games. "Sign in with Lichess" stays the one action, and the note that Blundr never posts
or plays for you stays. Follows the theme (system light or dark).

## Constraints

- **Boards:** every board's click-to-move comes from `utils/clickToMove.ts`, and a board's own
  highlights go in as its `squareStyles`, never as `customSquareStyles` (a test checks every
  board). Promotions go through `utils/promotion.ts`. Keep both.
- **Charts** (`ComboChart`, `Sparkline`, `TacticRateChart`) take colours as props today, some
  hard-coded hex in pages: they must read theme tokens so they switch with the theme.
- **Schema:** `users.onboarded_at` (nullable datetime), added the manual way in
  `db.create_tables()` (no Alembic), and set for every existing user in the same migration. Back
  up the production DB before deploy.
- **Settings** in production come only through `docker-compose.yml`'s `environment:` block: any
  new setting goes there too.
- **Tests:** frontend tests (Vitest) must pass in both themes where they check colours; backend
  tests for the onboarding flag and the early tactics start.
- **Accessibility:** text and icons meet WCAG AA contrast in both themes; the mascot is
  decorative.

## Delivery

Four PRs, in this order (each ships on its own):

1. **Theme:** tokens, light and dark, theme switch, board colours, logo and favicon, icons,
   every screen and chart moved onto tokens, all in this PR (about 45 hard-coded colours in
   components and 40 in `index.css`; no screen left on the old palette). No layout changes.
   Accepted when screenshots of Home, a course, the tactics board, an endgame run, Woodpecker,
   Settings and the analysis board look right in both themes, and text passes AA contrast. No
   visual-regression harness; one Vitest test that the theme switch sets `data-theme`, and the
   existing tests that check colours updated to the tokens.
2. **Mascot and landing page:** the five poses, the new landing page, course cards with the
   mini board.
3. **Home and `/train`:** the new Home and the training session.
4. **Onboarding:** `/welcome`, `users.onboarded_at`, the early tactics start and the first import.

## Left to the builder

- Exact generated colour values (close to the table above), the type-scale sizes, the icon
  shapes, and the mascot's final drawing.
- How `/train` learns that an item finished; the minutes estimate per item; whether "Train" gets
  a navigation entry.
- How goals scale for 5 and 20 minutes.
- How the tactics check starts early, and how the first import ignores `sync_days_back`.
- Whether the time controls are pre-selected from the Lichess profile.
- Tooling: `@material/material-color-utilities` is allowed as a devDependency for
  `frontend/scripts/make-theme.mjs`; its generated CSS is committed. Favicon PNGs are generated
  once from the SVG with any local tool and committed (no build-time step).
