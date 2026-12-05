import type { TacticHistory, TacticHistoryDay } from '../types';

/**
 * The tactic's review history after solving, as a strip of dots (specs/features/03-tactics/
 * tactics-polish.md, H): one per past day (green: no wrong answer that day, red: any), then
 * today's run, outlined. Beside it, right answers over all answers (past plus this run) and
 * when the tactic comes back.
 */

interface Props {
  history: TacticHistory;
  today: 'right' | 'wrong'; // this run: solved without a miss, or not
  graded: { right: number; answers: number }; // this run's graded answers
  nextDue: string | null; // the latest due_at this run's answers returned (ISO, naive UTC)
  now?: Date; // tests
}

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;

/** A naive-UTC time from the backend as a Date. */
const utc = (iso: string) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso : `${iso}Z`);

/** "2 Dec" (in the browser's locale) for a "YYYY-MM-DD" local day. */
export function dayLabel(date: string): string {
  const [y, m, d] = date.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

/** "back in 10 minutes" / "back later today" / "back tomorrow" / "back in 6 days". */
export function backIn(due: string, now: Date = new Date()): string {
  const ms = utc(due).getTime() - now.getTime();
  if (ms < HOUR) {
    const minutes = Math.max(1, Math.round(ms / MINUTE));
    return `back in ${minutes} minute${minutes === 1 ? '' : 's'}`;
  }
  if (ms < DAY) return 'back later today';
  const days = Math.round(ms / DAY);
  return days <= 1 ? 'back tomorrow' : `back in ${days} days`;
}

function dayTitle(day: TacticHistoryDay): string {
  const parts = [];
  if (day.right) parts.push(`${day.right} right`);
  if (day.wrong) parts.push(`${day.wrong} wrong`);
  return `${dayLabel(day.date)}: ${parts.join(', ')}`;
}

export default function TacticHistoryStrip({ history, today, graded, nextDue, now }: Props) {
  const first = history.answers === 0;
  const right = history.right + graded.right;
  const answers = history.answers + graded.answers;
  const parts = [first ? "First time you've seen this one." : `${right} of ${answers} right`];
  if (nextDue && graded.answers > 0) parts.push(backIn(nextDue, now));
  const summary = parts.join(' · ');
  const days = first ? [] : history.days;
  const pastWrong = days.filter((d) => d.wrong > 0).length;
  const label = [
    first ? '' : `${days.length} earlier day${days.length === 1 ? '' : 's'}, ${pastWrong} with a wrong answer`,
    `today ${today}`,
    summary,
  ].filter(Boolean).join('; ');

  return (
    <div className="tactic-history" role="img" aria-label={label}>
      <span className="history-dots" aria-hidden="true">
        {days.map((d) => (
          <span key={d.date} className={`history-dot ${d.wrong ? 'wrong' : 'right'}`} title={dayTitle(d)} />
        ))}
        <span className={`history-dot today ${today}`} title={`Today: ${today === 'right' ? 'solved' : 'missed'}`} />
      </span>
      <span className="history-text">{summary}</span>
    </div>
  );
}
