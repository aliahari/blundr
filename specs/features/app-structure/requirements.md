# App structure: Home, four sections, daily rings — Requirements

Roadmap: [App structure](../../roadmap.md#app-structure-2026-12-01) · Planned 2026-12-01 with the owner.

## Why

The app grew tab by tab (Dashboard, Learn with Blunders/Openings, Repertoire), and the word
"blunder" no longer matches what's trained since Phase 3 turned blunders into tactics. The owner
wants the app organised by the four parts of the game, a Home that shows progress at a glance, and
a daily habit loop like Apple Health's rings. Reviews get simpler: right or wrong, no grade
buttons.

## Decisions (owner, 2026-12-01)

1. **Home + four sections:** Home (stats + rings), Openings, Tactics, Strategy, Endgames, plus
   Settings. Strategy and Endgames show "coming soon" until Phases 5 and 4 ship.
2. **No "blunder" in the UI.** Stats talk about tactics (missed / allowed per 100 moves). This
   supersedes Phase 3 R5.3 (the blunder-rate chart stayed unchanged).
3. **Tactic cards live under Tactics**, one queue (practice by theme, Phase 3 F2, was dropped).
4. **Openings train course variations only.** Lines from the old step-by-step builder, and moves
   accepted from games, stop being trained. They are hidden, not deleted (Claude's call, so it's
   reversible). The builder and navigator screens go. The repertoire overview stays as an option,
   showing only course lines.
5. **A course page separates "Review" (variations with due moves) from "Learn a new variation".**
6. **Leaving a course line in a real game counts as a wrong answer** for that move: it is reset
   and due again.
7. **No grade buttons anywhere.** Right = "good"; wrong = the card starts over (repetitions 0,
   interval 0, ease back to 2.5, due in 10 minutes). With ease never changing, every card follows
   the same ladder: 1, 6, 15, 37.5, 94… days.
8. **Rings = items trained today vs a goal the user sets** (option A). A tactic counts once, an
   opening variation counts once. Defaults (Claude's call): 10 tactics, 5 variations. Only areas
   with training get a ring (openings and tactics now).
9. **Routing: react-router** (option B), one URL per section and page. Reverses CLAUDE.md's
   "no router". nginx already falls back to `index.html` (`frontend/nginx.conf`), so deep links
   work in production.

## Workstreams, in order

Each has its own spec + tasks, written to be handed to a fresh session.

| # | Workstream | File | Starts when |
|---|---|---|---|
| W1 | Right/wrong answers, no grade buttons | [pass-fail-grading.md](pass-fail-grading.md) | Tactics PR #57 is merged |
| W2 | Router, Home, four sections, tactics stats | [navigation-home.md](navigation-home.md) | W1 is merged (both edit the review components) |
| W3 | Course-only openings, course page Review / Learn | [course-openings.md](course-openings.md) | W2 is merged |
| W4 | Daily rings and goals | [daily-rings.md](daily-rings.md) | W2 is merged; can run in parallel with W3 (no shared files except `CLAUDE.md`'s log) |

## Done when

- Every page is reachable by URL, Back works, and no screen says "blunder".
- A user with two courses opens one and sees its due variations apart from its new ones; a game
  where they left a course line makes that move due and reset.
- Answering any card needs no grade button.
- Home shows an openings ring and a tactics ring that fill as the day's items are trained and
  close at the user's goals.
