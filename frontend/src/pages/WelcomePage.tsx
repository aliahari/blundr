import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  finishOnboarding, getAnalysisStatus, getCourses, getSettings, getStatsOverview,
  getSuggestedOpenings, getTrainingPlan, searchOpenings, startCourse, startSync, updateSettings,
} from '../services/api';
import Knight from '../components/mascot/Knight';
import { toUci } from '../components/repertoire/OpeningPicker';
import { IconEndgames, IconOpenings, IconTactics } from '../components/icons';
import { DailyMinutes, goalsForMinutes } from '../utils/goals';
import type {
  AnalysisStatus, Color, CourseOut, NamedLine, StatsOverview, SuggestedFamily,
} from '../types';

const GAME_TYPES = ['bullet', 'blitz', 'rapid', 'classical', 'correspondence'];
const POLL_MS = 2500;
const SUGGEST_MS = 15000;

const AREAS = [
  { Icon: IconOpenings, text: 'Openings: learn lines that answer what you actually meet.' },
  { Icon: IconTactics, text: 'Tactics: the ones you missed or walked into.' },
  { Icon: IconEndgames, text: 'Endgames: play out the wins and draws that slipped.' },
];

const capital = (s: string) => s[0].toUpperCase() + s.slice(1);

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);

interface Props {
  /** The user is now onboarded: / stops redirecting here. */
  onFinished: () => void;
}

/**
 * Onboarding (specs/features/redesign/design.md), shown once. No step is saved: a
 * reload starts again at step 1, and each step copes with a sync already running or
 * done. Skip on any step ends it.
 */
export default function WelcomePage({ onFinished }: Props) {
  const navigate = useNavigate();
  const [step, setStep] = useState(1);
  const [gameTypes, setGameTypes] = useState<string[] | null>(null);
  const [minutes, setMinutes] = useState<DailyMinutes>(10);
  const [sync, setSync] = useState<AnalysisStatus | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);
  const [picked, setPicked] = useState<Partial<Record<Color, CourseOut>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getSettings()
      .then((s) => setGameTypes((t) => t ?? s.sync_game_types))
      .catch(() => setGameTypes((t) => t ?? ['rapid', 'blitz']));
    // Courses from an earlier, unfinished visit count as already picked
    (['white', 'black'] as const).forEach((color) => {
      getCourses(color)
        .then((cs) => { if (cs[0]) setPicked((p) => ({ ...p, [color]: cs[0] })); })
        .catch(() => {});
    });
  }, []);

  const finish = async (to: string = '/') => {
    setBusy(true);
    try {
      await finishOnboarding();
    } catch (err) {
      // Never trap anyone here: it's only shown again next time
      console.warn('Onboarding not saved', err);
    }
    onFinished();
    navigate(to, { replace: true });
  };

  // The POST answers only once Lichess has sent the games, so nothing waits for it.
  // While a sync runs, or just after one, the server starts no second one.
  const runSync = () => {
    setSyncError(null);
    startSync(false)
      .then(setSync)
      .catch((err) => setSyncError(message(err, 'Sync failed')));
  };

  const saveAndGoOn = async (save: () => Promise<unknown>, next: () => void) => {
    setBusy(true);
    setError(null);
    try {
      await save();
      next();
    } catch (err) {
      setError(message(err, "Couldn't save that."));
    } finally {
      setBusy(false);
    }
  };

  const toggle = (type: string) =>
    setGameTypes((t) => (t?.includes(type) ? t.filter((x) => x !== type) : [...(t ?? []), type]));

  return (
    <div className="welcome">
      <p className="welcome-step type-label-l">Step {step} of 5</p>
      {error && <div className="error-message">{error}</div>}

      {step === 1 && (
        <section className="welcome-body">
          <Knight pose="waving" size={140} />
          <h2 className="type-headline-m">Welcome to Blundr</h2>
          <p className="type-body-l">I'll find the mistakes in your games and turn them into training.</p>
          <ul className="welcome-areas">
            {AREAS.map(({ Icon, text }) => (
              <li key={text}><span className="icon-chip"><Icon /></span>{text}</li>
            ))}
          </ul>
          <button type="button" className="btn btn-primary" onClick={() => setStep(2)}>Get started</button>
        </section>
      )}

      {step === 2 && (
        <section className="welcome-body">
          <h2 className="type-headline-m">Your games</h2>
          <p className="type-body-l">Which time controls do you play?</p>
          <div className="welcome-choices">
            {GAME_TYPES.map((type) => {
              const on = !!gameTypes?.includes(type);
              return (
                <button key={type} type="button" aria-pressed={on} disabled={!gameTypes}
                  className={`chip ${on ? 'chip-selected' : ''}`} onClick={() => toggle(type)}>
                  {capital(type)}
                </button>
              );
            })}
          </div>
          <button type="button" className="btn btn-primary" disabled={busy || !gameTypes?.length}
            onClick={() => saveAndGoOn(
              () => updateSettings({ sync_game_types: gameTypes! }),
              () => { runSync(); setStep(3); },
            )}>
            Continue
          </button>
        </section>
      )}

      {step === 3 && (
        <section className="welcome-body">
          <h2 className="type-headline-m">Your daily time</h2>
          <p className="type-body-l">How long do you want to train on a normal day? You can change it in Settings.</p>
          <div className="welcome-choices">
            {([5, 10, 20] as const).map((m) => {
              const g = goalsForMinutes(m);
              return (
                <button key={m} type="button" aria-pressed={minutes === m}
                  className={`card-outlined welcome-time ${minutes === m ? 'welcome-time-selected' : ''}`}
                  onClick={() => setMinutes(m)}>
                  <strong>{m} minutes</strong>
                  <span>{g.goal_openings} openings · {g.goal_tactics} tactics · {g.goal_endgames} endgame{g.goal_endgames > 1 ? 's' : ''}</span>
                </button>
              );
            })}
          </div>
          <button type="button" className="btn btn-primary" disabled={busy}
            onClick={() => saveAndGoOn(() => updateSettings(goalsForMinutes(minutes)), () => setStep(4))}>
            Continue
          </button>
        </section>
      )}

      {step === 4 && (
        <Looking sync={sync} syncError={syncError} onRetry={runSync}
          picked={picked}
          onPicked={(course) => setPicked((p) => ({ ...p, [course.color]: course }))}
          onContinue={() => setStep(5)} />
      )}

      {step === 5 && <Ready course={picked.white ?? picked.black} busy={busy} onGo={finish} />}

      <button type="button" className="btn btn-text" disabled={busy} onClick={() => finish()}>
        Skip
      </button>
    </div>
  );
}

interface LookingProps {
  sync: AnalysisStatus | null; // what starting the sync answered
  syncError: string | null;
  onRetry: () => void;
  picked: Partial<Record<Color, CourseOut>>;
  onPicked: (course: CourseOut) => void;
  onContinue: () => void;
}

/** Step 4: the sync's progress, and a first opening course for each colour meanwhile. */
function Looking({ sync, syncError, onRetry, picked, onPicked, onContinue }: LookingProps) {
  const [status, setStatus] = useState<AnalysisStatus | null>(null);
  const [overview, setOverview] = useState<StatsOverview | null>(null);

  useEffect(() => {
    let cancelled = false;
    const read = () => {
      Promise.all([getAnalysisStatus(), getStatsOverview()])
        .then(([s, o]) => { if (!cancelled) { setStatus(s); setOverview(o); } })
        .catch(() => {}); // the next tick tries again
    };
    read();
    const timer = setInterval(read, POLL_MS);
    return () => { cancelled = true; clearInterval(timer); };
  }, []);

  // "idle" once starting it was answered: nothing runs, because it ran recently (a reload
  // later on) or the server restarted and lost the job
  const finished = status != null && !status.sync_running && (
    status.state === 'done' || status.state === 'error'
    || (status.state === 'idle' && sync != null));
  const games = overview?.games_analyzed ?? 0;
  const tactics = (overview?.tactics_missed ?? 0) + (overview?.tactics_allowed ?? 0);
  const failed = syncError ?? (status?.state === 'error' ? status.error : null);
  const total = status?.state === 'running' ? status.games_total : 0;

  let progress: string;
  if (total > 0) progress = `${status!.games_done} / ${total} games · ${tactics} tactics found`;
  else if (!finished) progress = 'Fetching your games from Lichess…';
  else if (games === 0) progress = 'No games found yet. Pick an opening by searching for it.';
  else progress = `${games} games · ${tactics} tactics found`;

  return (
    <section className="welcome-body">
      <Knight pose="thinking" size={120} />
      <h2 className="type-headline-m">While I look at your games</h2>
      {failed ? (
        <div className="error-message">
          {failed}{' '}
          <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>Try again</button>
        </div>
      ) : (
        <p className="type-body-l" role="status">{progress}</p>
      )}
      {total > 0 && (
        <div className="progress-bar welcome-progress">
          <div className="progress-fill" style={{ width: `${Math.round((status!.games_done / total) * 100)}%` }} />
        </div>
      )}
      <p className="type-body-m">Meanwhile, pick a first opening to learn. This is optional.</p>
      <div className="welcome-picks">
        {(['white', 'black'] as const).map((color) => (
          <ColourPick key={color} color={color} refresh={!finished}
            course={picked[color]} onPicked={onPicked} />
        ))}
      </div>
      <button type="button" className="btn btn-primary" onClick={onContinue}>Continue</button>
    </section>
  );
}

interface ColourPickProps {
  color: Color;
  refresh: boolean; // the sync still runs: suggestions keep filling in
  course?: CourseOut;
  onPicked: (course: CourseOut) => void;
}

function ColourPick({ color, refresh, course, onPicked }: ColourPickProps) {
  const [suggested, setSuggested] = useState<SuggestedFamily[]>([]);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<NamedLine[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const alive = useRef(true);

  const load = useCallback(() => {
    getSuggestedOpenings(color)
      .then((s) => { if (alive.current) setSuggested(s); })
      .catch(() => {});
  }, [color]);

  // Once more when the sync ends, so the last games count
  useEffect(() => {
    alive.current = true;
    load();
    const timer = refresh ? setInterval(load, SUGGEST_MS) : undefined;
    return () => { alive.current = false; clearInterval(timer); };
  }, [load, refresh]);

  useEffect(() => {
    const q = query.trim();
    if (!q) { setResults(null); return; }
    let cancelled = false;
    const timer = setTimeout(() => {
      searchOpenings(q)
        .then((r) => { if (!cancelled) setResults(r); })
        .catch((err) => { if (!cancelled) setError(message(err, 'Search failed.')); });
    }, 300);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [query]);

  const pick = async (line: NamedLine) => {
    setBusy(true);
    setError(null);
    try {
      onPicked(await startCourse(color, toUci(line.sans)));
    } catch (err) {
      setError(message(err, "Couldn't start that course."));
    } finally {
      setBusy(false);
    }
  };

  const title = `As ${capital(color)}`;
  const choice = (line: NamedLine, label: string, note: string) => (
    <li key={`${line.eco}-${line.name}`}>
      <button type="button" className="opening-card" disabled={busy} onClick={() => pick(line)}>
        <strong>{label}</strong>
        <span className="colour-home-note">{note}</span>
      </button>
    </li>
  );

  return (
    <div className="card-outlined welcome-pick">
      <h3 className="type-title-m">{title}</h3>
      {course ? (
        <p className="welcome-picked">✓ {course.name}</p>
      ) : (
        <>
          {suggested.length > 0 && (
            <>
              <p className="colour-home-note">Suggested from your games</p>
              <ul>{suggested.slice(0, 3).map((s) => choice(s.line, s.family, `${s.games} game${s.games === 1 ? '' : 's'}`))}</ul>
            </>
          )}
          <input className="input" type="search" aria-label={`Search openings as ${capital(color)}`}
            placeholder="Search (e.g. Vienna, B12)" value={query}
            onChange={(e) => setQuery(e.target.value)} />
          {results && results.length > 0 && (
            <ul>{results.slice(0, 5).map((r) => choice(r, r.name, r.eco))}</ul>
          )}
          {results?.length === 0 && <p className="intro-note">No openings match.</p>}
        </>
      )}
      {error && <div className="error-message">{error}</div>}
    </div>
  );
}

/** Step 5: straight into the first lesson, if there is one. */
function Ready({ course, busy, onGo }: { course?: CourseOut; busy: boolean; onGo: (to: string) => void }) {
  const [tacticDue, setTacticDue] = useState<boolean | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const read = () => {
      getTrainingPlan()
        .then((plan) => (plan.find((p) => p.area === 'tactics')?.due ?? 0) > 0)
        .catch(() => false)
        .then((due) => {
          if (cancelled) return;
          setTacticDue(due);
          if (!due) timer = setTimeout(read, POLL_MS); // the first one may be moments away
        });
    };
    read();
    return () => { cancelled = true; clearTimeout(timer); };
  }, []);

  if (tacticDue === null) return <p className="type-body-l">Loading…</p>;

  const [label, to, note] = tacticDue
    ? ['Your first lesson', '/tactics', 'I found a tactic in one of your games.']
    : course
      ? ['Start your opening course', `/openings/${course.color}/courses/${course.id}/learn`,
        'Your tactics are still on the way. Home shows when they are in.']
      : ['Go to Home', '/', 'Your tactics are still on the way. Home shows when they are in.'];

  return (
    <section className="welcome-body">
      <Knight pose={tacticDue ? 'celebrating' : 'pointing'} size={140} />
      <h2 className="type-headline-m">Ready</h2>
      <p className="type-body-l">{note}</p>
      <button type="button" className="btn btn-primary" disabled={busy} onClick={() => onGo(to)}>
        {label}
      </button>
    </section>
  );
}
