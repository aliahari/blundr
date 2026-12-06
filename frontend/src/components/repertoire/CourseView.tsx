import { useCallback, useEffect, useRef, useState } from 'react';
import { Chessboard } from 'react-chessboard';
import { Chess } from 'chess.js';
import {
  ApiError, conflictsOf, getCourseStep, goDeeper, playCourseMove, postTrainingRun, reportDrillRun,
} from '../../services/api';
import type { CourseConflict, CourseOut, CourseStep } from '../../types';
import BoardWithPanel from '../BoardWithPanel';
import { ExplanationBox } from '../LineReview';
import { TheirMove } from '../ExplanationPanel';
import AnalyseButton from '../AnalyseButton';
import ConflictDialog from './ConflictDialog';
import { pct } from './cells';
import { useClickToMove } from '../../utils/clickToMove';
import { promotionFor } from '../../utils/promotion';
import MoveList, { ALSO_GOOD_SQUARE, OutOfTheoryTag } from '../MoveList';
import { BOARD_DARK, BOARD_LIGHT, RIGHT_ARROW, VIEWED_ARROW } from '../../utils/boardColors';

/**
 * Playing a course (specs/features/02-openings/opening-course.md): the server
 * hands out one step at a time from `line` (uci moves from the start). The
 * opponent's replies play themselves; your new moves are shown with their
 * explanation and an arrow, moves you know are asked without help until a
 * wrong one. Off the spine you can swap to one of the other options.
 *
 * A variation with a new move is then replayed from the start (the drill)
 * until it has two clean runs in a row: every move of yours asked without
 * help, a wrong one marks the run unclean. The client reports each run.
 */

const OPPONENT_MS = 450;
const BUSY_RETRY_MS = 1500;
const BUSY_TRIES = 10;
const ALSO_GOOD_MS = 600; // an also-good move stays on the board this long

type Status = 'loading' | 'thinking' | 'ready' | 'error';
type LastRun = 'clean' | 'mistake' | 'learned' | null;
/** The opponent's move on screen: shown as it plays, and kept, unchanged, for your reply. */
type Theirs = { ply: number; label: string; text: string | null; share: number | null };

/** "3.f4" or "3...exf4" for the move about to be played from `fen`. */
function numberedMove(fen: string, san: string): string {
  const [, turn, , , , full] = fen.split(' ');
  return `${full}${turn === 'w' ? '.' : '...'}${san}`;
}

function lineSans(line: string[]): string[] {
  const chess = new Chess();
  return line.map((uci) => chess.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] }).san);
}

/** "3...Nf6": the last move of `line` numbered on its own, or null at the start. */
function lastMove(line: string[]): string | null {
  if (!line.length) return null;
  const chess = new Chess();
  let san = '';
  for (const uci of line) san = chess.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] }).san;
  const ply = line.length - 1;
  return `${Math.floor(ply / 2) + 1}${ply % 2 === 0 ? '.' : '...'}${san}`;
}

function fenAfter(fen: string, uci: string): string {
  const chess = new Chess(fen);
  chess.move({ from: uci.slice(0, 2), to: uci.slice(2, 4), promotion: uci[4] });
  return chess.fen();
}

export default function CourseView({ course, onExit, exitLabel }: {
  course: CourseOut;
  onExit: () => void;
  exitLabel?: string; // the exit link's text; the colour's openings by default
}) {
  const [line, setLine] = useState<string[]>([]);
  const [step, setStep] = useState<CourseStep | null>(null);
  const [fen, setFen] = useState(new Chess().fen());
  const [status, setStatus] = useState<Status>('loading');
  const [error, setError] = useState<string | null>(null);
  const [wrong, setWrong] = useState(false);
  const [depth, setDepth] = useState(course.depth);
  const [atCap, setAtCap] = useState(false);
  const [pending, setPending] = useState<{ uci: string; conflicts: CourseConflict[] } | null>(null);
  // The drill: whether this run is a replay, whether it's still clean, how the last one went
  const [drilling, setDrilling] = useState(false);
  const [runClean, setRunClean] = useState(true);
  const [lastRun, setLastRun] = useState<LastRun>(null);
  const [theirs, setTheirs] = useState<Theirs | null>(null);
  // A sound move that isn't the course's, just played (course-review-learn C2)
  const [alsoGood, setAlsoGood] = useState<{ san: string; from: string; to: string } | null>(null);
  const resetTimer = useRef<number | undefined>(undefined);
  // Looking back over the variation: the ply being viewed (null = playing), and
  // each ply's step as it was shown
  const [view, setView] = useState<number | null>(null);
  const history = useRef<Map<number, CourseStep>>(new Map());
  const clickToMove = useClickToMove();
  const run = useRef(0); // the latest request; older ones are dropped
  const retry = useRef<() => void>(() => {});
  const timer = useRef<number | undefined>(undefined);

  /** One server call that answers with a step at `next`; a busy engine is retried. */
  const fetchStep = useCallback(async (
    call: () => Promise<CourseStep>, next: string[],
    onConflict?: (c: CourseConflict[]) => void,
    onError?: () => void, // instead of retrying `call`: the caller resets and sets `retry`
  ) => {
    const id = ++run.current;
    retry.current = () => { fetchStep(call, next, onConflict, onError); };
    setStatus('loading');
    setError(null);
    for (let tries = 1; ; tries++) {
      try {
        const s = await call();
        if (id !== run.current) return;
        if (next.length === 0) { // a run from the start: a replay while a drill is on
          setDrilling(!!s.drill);
          setRunClean(true);
          history.current = new Map();
          setView(null);
        }
        history.current.set(next.length, s);
        // A variation (learned or replayed) played to its end: the daily ring (daily-rings.md)
        if (s.kind === 'end' && next.length > 0) postTrainingRun('openings', course.id);
        setLine(next);
        setStep(s);
        window.clearTimeout(resetTimer.current);
        setAlsoGood(null);
        setFen(s.fen);
        setWrong(false);
        setStatus('ready');
        return;
      } catch (err) {
        if (id !== run.current) return;
        if (err instanceof ApiError && err.status === 503 && tries < BUSY_TRIES) {
          setStatus('thinking');
          await new Promise((r) => window.setTimeout(r, BUSY_RETRY_MS));
          if (id !== run.current) return;
          continue;
        }
        const conflicts = conflictsOf(err);
        if (conflicts && onConflict) {
          setStatus('ready');
          onConflict(conflicts);
          return;
        }
        onError?.();
        setError(err instanceof ApiError && err.status === 503
          ? 'The engine is busy. Try again in a moment.'
          : err instanceof Error ? err.message : "Couldn't load the next move.");
        setStatus('error');
        return;
      }
    }
  }, [course.id]);

  const load = useCallback((next: string[]) => {
    fetchStep(() => getCourseStep(course.id, next), next);
  }, [course.id, fetchStep]);

  useEffect(() => {
    load([]);
    return () => { run.current++; window.clearTimeout(timer.current); window.clearTimeout(resetTimer.current); };
  }, [load]);

  // The opponent's reply plays itself, then the next step is fetched
  useEffect(() => {
    if (status !== 'ready' || step?.kind !== 'theirs' || !step.move_uci) return;
    const uci = step.move_uci;
    timer.current = window.setTimeout(() => {
      setFen(fenAfter(step.fen, uci));
      load([...line, uci]);
    }, OPPONENT_MS);
    return () => window.clearTimeout(timer.current);
  }, [status, step, line, load]);

  // The opponent's move: from the step that plays it, kept for the step that
  // answers it, so the panel doesn't change text in between
  useEffect(() => {
    if (step?.kind === 'theirs' && step.move_san) {
      setTheirs({ ply: line.length, label: numberedMove(step.fen, step.move_san),
                  text: step.their_move, share: step.share });
    } else if (step?.kind === 'yours' && line.length > 0) {
      setTheirs((prev) => prev && prev.ply === line.length - 1
        ? { ...prev, text: prev.text ?? step.their_move }
        : { ply: line.length - 1, label: lastMove(line) ?? '', text: step.their_move, share: null });
    } else {
      setTheirs(null);
    }
  }, [step, line]);

  // The end of a replay: report it, and go on from the step it returns
  useEffect(() => {
    if (status !== 'ready' || step?.kind !== 'end' || !step.drill || !drilling) return;
    const { line: drilled, clean_runs: before, needed } = step.drill;
    const clean = runClean;
    fetchStep(() => reportDrillRun(course.id, drilled, clean).then((s) => {
      setLastRun(!clean ? 'mistake' : before + 1 >= needed ? 'learned' : 'clean');
      return s;
    }), []);
  }, [status, step, drilling, runClean, course.id, fetchStep]);

  const play = (uci: string, replace = false) => {
    if (!step) return;
    setPending(null);
    setFen(fenAfter(step.fen, uci));
    const at = line;
    fetchStep(() => playCourseMove(course.id, at, uci, replace), [...at, uci], (conflicts) => {
      setFen(step.fen);
      setPending({ uci, conflicts });
    }, () => {
      // The move didn't go through: take it back; Retry asks for the step again
      setFen(step.fen);
      retry.current = () => load(at);
    });
  };

  const yourTurn = status === 'ready' && step?.kind === 'yours' && !!step.move_uci && !pending
    && view === null;

  // Back and forward over the moves played in this variation (not in a drill
  // replay, where it would show the answers)
  const canBrowse = !drilling && line.length > 0;
  const back = useCallback(() => {
    if (!canBrowse) return;
    setView((v) => Math.max(0, (v ?? line.length) - 1));
  }, [canBrowse, line.length]);
  const forward = useCallback(() => {
    setView((v) => (v === null || v + 1 >= line.length ? null : v + 1));
  }, [line.length]);
  useEffect(() => {
    if (!canBrowse) setView(null);
  }, [canBrowse]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA')) return;
      if (e.key === 'ArrowLeft') { back(); e.preventDefault(); }
      if (e.key === 'ArrowRight') { forward(); e.preventDefault(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [back, forward]);
  const viewed = view !== null ? history.current.get(view) : undefined;

  const onPieceDrop = (from: string, to: string, piece: string): boolean => {
    if (!yourTurn || !step?.move_uci) return false;
    const game = new Chess(step.fen);
    let tried;
    try {
      const promotion = promotionFor(game, from, to, piece, [step.move_uci]);
      tried = game.move({ from, to, promotion });
    } catch {
      return false;
    }
    const uci = tried.from + tried.to + (tried.promotion ?? '');
    setLastRun(null); // the last run's note goes with the next move tried
    window.clearTimeout(resetTimer.current);
    setAlsoGood(null);
    if (uci !== step.move_uci && step.known && step.also_good.includes(uci)) {
      // Asked from memory, a sound move that isn't the course's: shown, then
      // taken back; not a mistake, and the course move isn't revealed
      const back = step.fen;
      setAlsoGood({ san: tried.san, from: tried.from, to: tried.to });
      setFen(game.fen());
      resetTimer.current = window.setTimeout(() => setFen(back), ALSO_GOOD_MS);
      return true;
    }
    if (uci !== step.move_uci) {
      setWrong(true);
      if (drilling) setRunClean(false);
      return false;
    }
    play(uci);
    return true;
  };

  const deeper = async () => {
    const id = ++run.current;
    setStatus('loading');
    try {
      const out = await goDeeper(course.id);
      if (id !== run.current) return;
      setDepth(out.depth);
      load([]);
    } catch (err) {
      if (id !== run.current) return;
      if (err instanceof ApiError && err.status === 400) {
        setAtCap(true);
        setStatus('ready');
      } else {
        retry.current = () => { deeper(); };
        setError(err instanceof Error ? err.message : "Couldn't make the course deeper.");
        setStatus('error');
      }
    }
  };

  const ownColor = course.color === 'white' ? 'w' : 'b';
  const showHelp = step?.kind === 'yours' && (!step.known || wrong);
  const viewedUci = view !== null ? line[view] : undefined;
  const arrows: Array<[any, any, string]> = viewedUci
    ? [[viewedUci.slice(0, 2), viewedUci.slice(2, 4), VIEWED_ARROW]]
    : showHelp && step?.move_uci && status === 'ready'
      ? [[step.move_uci.slice(0, 2), step.move_uci.slice(2, 4), RIGHT_ARROW]] : [];
  const drill = step ? step.drill : course.drill;
  const done = step?.done ?? course.done;
  const total = step?.total ?? course.total;
  const complete = step?.complete ?? course.complete;
  // This variation's moves: a replay's length is known; a first pass is expected
  // to reach your move at the course's depth, and is full once it ends
  const variationEnded = step?.kind === 'end';
  const variationPlies = variationEnded ? line.length
    : drilling && drill ? drill.line.length
    : Math.max(course.color === 'white' ? 2 * depth - 1 : 2 * depth, line.length + 1);
  const variationPct = variationPlies > 0 ? Math.round((Math.min(line.length, variationPlies) / variationPlies) * 100) : 0;
  const others = step && !step.on_spine ? step.options.filter((o) => o.uci !== step.move_uci) : [];

  const board = (
    <>
      <div className="review-board">
        <Chessboard
          promotionDialogVariant="modal"
          position={viewed ? viewed.fen : fen}
          onPieceDrop={onPieceDrop}
          {...clickToMove({
            fen: step?.fen ?? fen, side: course.color, enabled: yourTurn, tryMove: onPieceDrop,
            squareStyles: alsoGood && !viewed
              ? { [alsoGood.from]: ALSO_GOOD_SQUARE, [alsoGood.to]: ALSO_GOOD_SQUARE } : undefined,
          })}
          boardOrientation={course.color}
          arePiecesDraggable={yourTurn}
          isDraggablePiece={({ piece }) => piece[0] === ownColor}
          animationDuration={250}
          customBoardStyle={{ borderRadius: '6px' }}
          customLightSquareStyle={{ backgroundColor: BOARD_LIGHT }}
          customDarkSquareStyle={{ backgroundColor: BOARD_DARK }}
          customArrows={arrows}
        />
      </div>
      <MoveList sans={lineSans(line)} outOfTheoryAt={step?.out_of_theory_at ?? null} />
      {/* Not during a drill run: the run's moves are asked (analysis-board design) */}
      {!drilling && (
        <div className="analyse-row">
          <AnalyseButton fen={viewed ? viewed.fen : fen} orientation={course.color} />
        </div>
      )}
      {canBrowse && (
        <div className="course-nav">
          <button type="button" className="btn btn-secondary btn-sm" onClick={back}
            disabled={view === 0} aria-label="Previous move" title="Previous move (←)">‹</button>
          <span className="muted">
            {view === null ? 'Look back over this variation'
              : viewed?.move_san ? numberedMove(viewed.fen, viewed.move_san) : ''}
          </span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={forward}
            disabled={view === null} aria-label="Next move" title="Next move (→)">›</button>
        </div>
      )}
    </>
  );

  // After your move, until the reply arrives: nothing of the move just played
  const sentMove = status === 'loading' && step?.kind === 'yours';
  // Only for this step's move (the effect above updates `theirs` just after a new step)
  const current = theirs && ((step?.kind === 'theirs' && theirs.ply === line.length)
    || (step?.kind === 'yours' && theirs.ply === line.length - 1));
  const theirMove = theirs && current && !sentMove ? (
    <TheirMove moveLabel={theirs.label} text={theirs.text}
      note={theirs.share !== null ? `${Math.round(theirs.share * 100)}% at your level` : null} />
  ) : null;

  const explanation = step?.move_san && (step.explanation
    ? <ExplanationBox explanation={step.explanation} moveSan={step.move_san} hideTheirMove={!!(current && theirs?.text)} />
    : step.why ? <p className="course-why">{step.why}</p> : null);

  // The named variation reached so far (at the move viewed, when looking back);
  // not repeated when it's the course's own name
  const named = viewed ? viewed.opening : step?.opening;
  const variationName = named && named.name !== course.name ? named : null;

  const panel = (
    <div className="course-panel">
      <div className="course-panel-head">
        <button type="button" className="link-button" onClick={onExit}>
          ← {exitLabel ?? `${course.color === 'white' ? 'White' : 'Black'} openings`}
        </button>
        <h3>{course.name}</h3>
        {variationName && (
          <p className="course-variation" title="The named opening reached so far">
            <span className="muted">{variationName.eco}</span> {variationName.name}
          </p>
        )}
        {total > 0 && (
          <div className="course-progress">
            <span className="progress-label"
              title={complete ? undefined : 'Still mapping the course: the count can grow'}>
              Variation {Math.min(done + 1, total)} of {total}
              {!complete && <> <span className="muted">so far</span></>}
            </span>
            <div className="progress-bar">
              <div className="progress-fill" style={{ width: `${Math.round((done / total) * 100)}%` }} />
            </div>
          </div>
        )}
        {step && (
          <div className="course-progress">
            <span className="progress-label">This variation</span>
            <div className="progress-bar" role="progressbar" aria-label="Moves played in this variation"
              aria-valuemin={0} aria-valuemax={100} aria-valuenow={variationPct}>
              <div className="progress-fill" style={{ width: `${variationPct}%` }} />
            </div>
          </div>
        )}
        {step && step.out_of_theory_at !== null && line.length > step.out_of_theory_at && (
          <p className="course-drill"><OutOfTheoryTag /></p>
        )}
        {drill && drilling && (
          <p className="course-drill">
            Replay {Math.min(drill.clean_runs + 1, drill.needed)} of {drill.needed}
            <span className="muted"> · no mistakes, in a row</span>
          </p>
        )}
      </div>

      {lastRun === 'clean' && <p className="attempt-correct">Clean run. Once more.</p>}
      {lastRun === 'mistake' && <p className="attempt-wrong">That run had a mistake. The count starts again.</p>}
      {lastRun === 'learned' && <p className="attempt-correct">Variation learned. On to the next.</p>}

      {status === 'loading' && !step && <p className="muted">Loading the course…</p>}
      {status === 'thinking' && <p className="muted">Thinking…</p>}
      {status === 'error' && (
        <div>
          <div className="error-message">{error}</div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => retry.current()}>Retry</button>
        </div>
      )}

      {viewed && viewed.move_uci && viewed.move_san && (
        <div className="course-review">
          {viewed.kind === 'theirs' ? (
            <TheirMove moveLabel={numberedMove(viewed.fen, viewed.move_san)} text={viewed.their_move}
              note={viewed.share !== null ? `${Math.round(viewed.share * 100)}% at your level` : null} />
          ) : (
            <>
              <p>You played <span className="sym move-good">{numberedMove(viewed.fen, viewed.move_san)}</span></p>
              {viewed.explanation
                ? <ExplanationBox explanation={viewed.explanation} moveSan={viewed.move_san} />
                : viewed.why ? <p className="course-why">{viewed.why}</p> : null}
            </>
          )}
          <button type="button" className="btn btn-primary btn-sm" onClick={() => setView(null)}>
            Back to the game
          </button>
        </div>
      )}

      {!viewed && step && status !== 'error' && status !== 'thinking' && (
        <>
          {/* In a replay, why they played it only after a mistake (course-review-learn C4) */}
          {(step.kind === 'theirs' || step.kind === 'yours') && (!drilling || wrong) && theirMove}

          {step.kind === 'yours' && step.move_san && !sentMove && (
            <>
              {wrong ? (
                <>
                  <p className="attempt-wrong">
                    Not this one — play <span className="sym move-good">{numberedMove(step.fen, step.move_san)}</span>
                  </p>
                  {drilling && <p className="muted">Mistake — this run doesn't count.</p>}
                </>
              ) : alsoGood ? (
                <p className="attempt-alt" role="status">
                  {alsoGood.san} is a good move, but not this course's. Find the course move.
                </p>
              ) : step.known ? (
                <p>Your move.</p>
              ) : (
                <p>Play <span className="sym move-good">{numberedMove(step.fen, step.move_san)}</span></p>
              )}
              {showHelp && explanation}
              {others.length > 0 && (
                <details className="course-options">
                  <summary>Other options</summary>
                  <ul>
                    {others.map((o) => (
                      <li key={o.uci}>
                        <button type="button" className="link-button" disabled={!yourTurn} onClick={() => play(o.uci)}>
                          {numberedMove(step.fen, o.san)}
                        </button>
                        <span className="colour-home-note">
                          {o.engine_rank !== null ? ` engine #${o.engine_rank}` : ''}
                          {o.level_share !== null ? ` · played ${pct(o.level_share)}` : ''}
                          {o.level_score !== null ? ` · scores ${pct(o.level_score)}` : ''}
                          {o.master_games > 0 ? ` · ${o.master_games} master games` : ''}
                        </span>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </>
          )}

          {step.kind === 'end' && step.drill && !drilling && (
            <>
              <p className="attempt-correct">New moves learned</p>
              <p>Now play it again, twice without a mistake.</p>
              <button type="button" className="btn btn-primary" disabled={status !== 'ready'} onClick={() => load([])}>
                Replay it
              </button>
            </>
          )}

          {step.kind === 'end' && !step.drill && !step.finished && (
            <>
              <p className="attempt-correct">Variation {step.done} of {step.total} done</p>
              <button type="button" className="btn btn-primary" disabled={status !== 'ready'} onClick={() => load([])}>
                Next variation
              </button>
            </>
          )}

          {step.kind === 'end' && step.finished && (
            <>
              <p className="attempt-correct">Course complete</p>
              {atCap ? (
                <p className="intro-note">This course is at its deepest.</p>
              ) : (
                <button type="button" className="btn btn-primary" disabled={status !== 'ready'} onClick={deeper}>
                  Go deeper: up to move {depth + 2}
                </button>
              )}
            </>
          )}
        </>
      )}

      {pending && (
        <ConflictDialog conflicts={pending.conflicts} busy={status === 'loading'}
          onNo={() => setPending(null)} onYes={() => play(pending.uci, true)} />
      )}
    </div>
  );

  return <BoardWithPanel board={board} panel={panel} />;
}
