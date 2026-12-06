import {
  IconEndgames, IconLichess, IconOpenings, IconStrategy, IconTactics,
} from './icons';
import Logo from './Logo';
import Knight from './mascot/Knight';
import { LICHESS_SIGN_IN_URL } from '../services/api';

interface LandingPageProps {
  /** A line saying why the last sign-in didn't work, if it didn't. */
  signInError?: string | null;
}

const AREAS = [
  { Icon: IconOpenings, name: 'Openings', body: 'Learn lines move by move, and see where your games left them.' },
  { Icon: IconTactics, name: 'Tactics', body: 'Solve the tactics you missed, and the ones you let your opponent have.' },
  { Icon: IconEndgames, name: 'Endgames', body: 'Play out the endings you let slip, until you can hold or win them.' },
  { Icon: IconStrategy, name: 'Strategy', body: 'Better plans for your middlegames.', soon: true },
];

/** The page signed-out visitors see: what Blundr trains, then Sign in with Lichess. */
function LandingPage({ signInError }: LandingPageProps) {
  return (
    <div className="landing">
      <section className="landing-hero">
        <Logo size={48} wordmark />
        <Knight pose="waving" size={160} className="landing-knight" />
        <h1 className="landing-hero-tagline type-display-s">Learn from your own games.</h1>
        <p className="landing-hero-sub">
          Blundr reads your Lichess games, finds where they went wrong with Stockfish, and
          turns that into training. Everything you practise comes from your own games.
        </p>
        {signInError && <p className="error-message" role="alert">{signInError}</p>}
        <div className="landing-cta">
          <a className="btn btn-primary btn-lichess" href={LICHESS_SIGN_IN_URL}>
            <IconLichess size={20} /> Sign in with Lichess
          </a>
        </div>
        <p className="landing-note">Blundr reads your public games. It never posts or plays for you.</p>
      </section>

      <ul className="landing-areas">
        {AREAS.map(({ Icon, name, body, soon }) => (
          <li className="card-outlined landing-area" key={name}>
            <span className="icon-chip"><Icon size={24} /></span>
            <h2 className="type-title-m">{name}</h2>
            {soon && <span className="chip landing-soon">Coming soon</span>}
            <p className="type-body-m">{body}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default LandingPage;
