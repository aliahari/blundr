import { useCallback, useEffect, useState } from 'react';
import { Navigate, NavLink, Route, Routes, useNavigate } from 'react-router-dom';
import {
  healthCheck, getMe, getToken, setToken, clearToken, getSettings, updateSettings, LICHESS_SIGN_IN_URL,
} from './services/api';
import { UserInfo } from './types';
import LandingPage from './components/LandingPage';
import HomePage from './pages/HomePage';
import WelcomePage from './pages/WelcomePage';
import {
  CourseLearnPage, CoursePage, CourseReviewPage, CourseVariationsPage, OpeningsColourPage,
  OpeningsLayout, RepertoirePage,
} from './pages/OpeningsPage';
import TacticsPage from './pages/TacticsPage';
import TacticsStatsPage from './pages/TacticsStatsPage';
import TacticsLayout from './pages/TacticsLayout';
import WoodpeckerDrill from './pages/WoodpeckerDrill';
import WoodpeckerPage from './pages/WoodpeckerPage';
import TrainPage from './pages/TrainPage';
import ComingSoonPage from './pages/ComingSoonPage';
import EndgamesPage from './pages/EndgamesPage';
import SettingsPage from './pages/SettingsPage';
import Logo from './components/Logo';
import {
  IconEndgames, IconHome, IconLichess, IconLogout, IconOpenings, IconStrategy, IconTactics,
} from './components/icons';

const SIGN_IN_ERRORS: Record<string, string> = {
  denied: 'You cancelled signing in on Lichess.',
  state: 'That sign-in link expired. Please try again.',
  lichess: "Lichess didn't answer. Please try again in a minute.",
};

// The top nav: Home, then the four parts of the game (specs/features/app-structure).
const SECTIONS = [
  { to: '/', label: 'Home', Icon: IconHome, end: true },
  { to: '/openings', label: 'Openings', Icon: IconOpenings },
  { to: '/tactics', label: 'Tactics', Icon: IconTactics },
  { to: '/strategy', label: 'Strategy', Icon: IconStrategy },
  { to: '/endgames', label: 'Endgames', Icon: IconEndgames },
];

const tabClass = ({ isActive }: { isActive: boolean }) => `tab ${isActive ? 'tab-active' : ''}`;

function App() {
  const navigate = useNavigate();
  const [user, setUser] = useState<UserInfo | null>(null);
  const [sessionChecked, setSessionChecked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Why the last sign-in didn't work, from a /#auth_error= redirect
  const [signInError, setSignInError] = useState<string | null>(null);

  const refreshUser = useCallback(async () => {
    const me = await getMe();
    setUser(me);
  }, []);

  // Restore session + check backend health on mount
  useEffect(() => {
    const init = async () => {
      // Back from signing in with Lichess: the server put our session token
      // (or what went wrong) in the URL fragment. Read it once, then drop it
      // from the address bar and history, and land on Home.
      const hash = new URLSearchParams(window.location.hash.slice(1));
      const auth = hash.get('auth');
      const authError = hash.get('auth_error');
      if (auth || authError) {
        if (auth) setToken(auth);
        if (authError) setSignInError(SIGN_IN_ERRORS[authError] ?? SIGN_IN_ERRORS.lichess);
        navigate('/', { replace: true }); // a history.replaceState: the fragment is gone
      }

      const isHealthy = await healthCheck();
      if (!isHealthy) {
        setError('Backend server is not running. Please start the backend first.');
      }
      if (getToken()) {
        try {
          await refreshUser();
        } catch {
          clearToken(); // stale/expired token
        }
      }
      setSessionChecked(true);
    };
    init();
    // Not `navigate`: in BrowserRouter its identity changes on every navigation,
    // and this must run once, on mount.
  }, [refreshUser]);

  // The rings' day starts at the user's midnight: keep the stored time zone
  // in step with the browser's (daily-rings.md), once per signed-in session.
  const userId = user?.id;
  useEffect(() => {
    if (userId == null) return;
    const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    if (!zone) return;
    getSettings()
      .then(s => (s.timezone !== zone ? updateSettings({ timezone: zone }) : undefined))
      .catch(err => console.warn('Time zone not saved', err));
  }, [userId]);

  const handleLogout = () => {
    clearToken();
    setUser(null);
    navigate('/');
  };

  const displayName = user?.display_name || user?.username || '';

  return (
    <div className="min-h-screen">
      {/* Top nav. Signed out, the landing page has its own logo instead. */}
      {(!sessionChecked || user) && (
        <header className="topnav">
          <div className="topnav-brand">
            <h1><Logo wordmark /></h1>
          </div>

          {user && (
            <>
              <nav className="topnav-tabs" aria-label="Sections">
                {SECTIONS.map((s) => (
                  <NavLink key={s.to} to={s.to} end={s.end} className={tabClass}>
                    <s.Icon size={18} />{s.label}
                  </NavLink>
                ))}
              </nav>

              <div className="topnav-user">
                <NavLink
                  to="/settings"
                  className={({ isActive }) => `topnav-profile ${isActive ? 'topnav-profile-active' : ''}`}
                  title="Settings"
                >
                  <span className="avatar">
                    {user.avatar_url
                      ? <img src={user.avatar_url} alt="" onError={(e) => { (e.target as HTMLImageElement).style.display = 'none'; }} />
                      : <span>{displayName.slice(0, 1).toUpperCase()}</span>}
                  </span>
                  <span className="topnav-name">{displayName}</span>
                </NavLink>
                <button type="button" className="logout-link" onClick={handleLogout}>
                  <IconLogout size={20} /> Log out
                </button>
              </div>
            </>
          )}
        </header>
      )}

      {user && !user.lichess_connected && (
        <div className="reconnect-banner" role="status">
          <span>Your Lichess sign-in has ended.</span>
          <a className="btn btn-primary btn-sm btn-lichess" href={LICHESS_SIGN_IN_URL}>
            <IconLichess size={16} /> Sign in with Lichess again
          </a>
        </div>
      )}

      <main className="container">
        {!sessionChecked ? (
          <div className="status-message"><p>Loading…</p></div>
        ) : !user ? (
          <>
            {error && <div className="error-message">{error}</div>}
            <LandingPage signInError={signInError} />
          </>
        ) : (
          <Routes>
            <Route
              path="/"
              element={user.onboarded
                ? <HomePage hasLichessAccount={Boolean(user.lichess_username)} name={displayName} />
                : <Navigate to="/welcome" replace />}
            />
            <Route
              path="/welcome"
              element={user.onboarded
                ? <Navigate to="/" replace />
                : <WelcomePage onFinished={() => setUser(u => u && { ...u, onboarded: true })} />}
            />
            <Route path="/train" element={<TrainPage isOwner={user.is_owner} />} />
            <Route path="/openings" element={<Navigate to="/openings/white" replace />} />
            <Route path="/openings/:color" element={<OpeningsLayout isOwner={user.is_owner} />}>
              <Route index element={<OpeningsColourPage />} />
              <Route path="courses/:courseId" element={<CoursePage />} />
              <Route path="courses/:courseId/review" element={<CourseReviewPage />} />
              <Route path="courses/:courseId/learn" element={<CourseLearnPage />} />
              <Route path="courses/:courseId/variations" element={<CourseVariationsPage />} />
              <Route path="repertoire" element={<RepertoirePage />} />
            </Route>
            <Route path="/tactics" element={<TacticsLayout />}>
              <Route index element={<TacticsPage />} />
              <Route path="woodpecker" element={<WoodpeckerPage />} />
              <Route path="woodpecker/:setId" element={<WoodpeckerDrill />} />
            </Route>
            <Route path="/stats/tactics" element={<TacticsStatsPage />} />
            <Route path="/strategy" element={<ComingSoonPage area="strategy" />} />
            <Route path="/endgames" element={<EndgamesPage />} />
            <Route path="/settings" element={<SettingsPage onSaved={refreshUser} />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        )}
      </main>
    </div>
  );
}

export default App;
