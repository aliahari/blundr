import { useEffect, useState } from 'react';
import { Navigate, NavLink, Outlet, useLocation, useNavigate, useParams } from 'react-router-dom';
import { getCourses } from '../services/api';
import type { Color, CourseOut } from '../types';
import BuilderView from '../components/repertoire/BuilderView';
import ColourHome from '../components/repertoire/ColourHome';
import CourseView from '../components/repertoire/CourseView';
import OverviewView from '../components/repertoire/OverviewView';
import OpeningPractice from '../components/OpeningPractice';

/**
 * Openings (specs/features/app-structure/navigation-home.md): a page per
 * colour with its courses, a course, the repertoire overview, and (until W3
 * moves review into courses) whole-line practice at /openings/practice.
 */

const COLORS: Color[] = ['white', 'black'];
const colorName = (c: Color) => (c === 'white' ? 'White' : 'Black');

/** The colour from the URL, or null when it isn't one. */
function useColor(): Color | null {
  const { color } = useParams();
  return COLORS.includes(color as Color) ? (color as Color) : null;
}

function BackToColour({ color }: { color: Color }) {
  return (
    <NavLink to={`/openings/${color}`} className="link-button colour-back">
      ← {colorName(color)} openings
    </NavLink>
  );
}

const tabClass = ({ isActive }: { isActive: boolean }) => `tab ${isActive ? 'tab-active' : ''}`;

/** The tabs above every Openings page: each colour, and line practice. */
function OpeningsTabs() {
  return (
    <div className="repertoire-head">
      <nav className="learn-tabs" aria-label="Openings">
        {COLORS.map((c) => (
          <NavLink key={c} to={`/openings/${c}`} className={tabClass}>With {colorName(c)}</NavLink>
        ))}
        <NavLink to="/openings/practice" className={tabClass}>Practise lines</NavLink>
      </nav>
    </div>
  );
}

/** Every page under /openings/:color. */
export function OpeningsLayout() {
  const color = useColor();
  if (!color) return <Navigate to="/openings/white" replace />;
  return (
    <div className="repertoire-tab">
      <OpeningsTabs />
      <Outlet />
    </div>
  );
}

/** /openings/:color — the colour page and its courses. */
export function OpeningsColourPage() {
  const color = useColor()!;
  const navigate = useNavigate();
  return (
    <ColourHome
      key={color}
      color={color}
      onStart={(course) => navigate(`/openings/${color}/courses/${course.id}`)}
      onOverview={() => navigate(`/openings/${color}/repertoire`)}
      onLearn={() => navigate('/openings/practice')}
    />
  );
}

/** /openings/:color/courses/:courseId — one course, loaded by id. */
export function CoursePage() {
  const color = useColor()!;
  const { courseId } = useParams();
  const navigate = useNavigate();
  const [course, setCourse] = useState<CourseOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setCourse(null);
    setError(null);
    getCourses(color)
      .then((courses) => {
        if (cancelled) return;
        const found = courses.find((c) => String(c.id) === courseId);
        if (found) setCourse(found);
        else setError("That course isn't one of yours.");
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load the course.");
      });
    return () => { cancelled = true; };
  }, [color, courseId]);

  if (error) {
    return (
      <>
        <BackToColour color={color} />
        <div className="error-message">{error}</div>
      </>
    );
  }
  if (!course) return <div className="status-message"><p>Loading the course…</p></div>;
  return <CourseView key={course.id} course={course} onExit={() => navigate(`/openings/${color}`)} />;
}

/** /openings/:color/repertoire — the overview of your lines. */
export function RepertoirePage() {
  const color = useColor()!;
  const navigate = useNavigate();
  return (
    <>
      <BackToColour color={color} />
      <OverviewView
        key={color}
        color={color}
        onBack={() => navigate(`/openings/${color}/builder`)}
        onOpenGap={(line) => navigate(`/openings/${color}/builder`, { state: { line } })}
      />
    </>
  );
}

/**
 * /openings/:color/builder — the step-by-step builder, reached only from the
 * overview. Interim: W3 removes the builder (requirements decision 4).
 */
export function BuilderPage() {
  const color = useColor()!;
  const navigate = useNavigate();
  const { state } = useLocation();
  const line = (state as { line?: string[] } | null)?.line ?? null;
  return (
    <>
      <BackToColour color={color} />
      <BuilderView
        key={`${color}:${line?.join(',') ?? ''}`}
        color={color}
        initialLine={line}
        onOpenOverview={() => navigate(`/openings/${color}/repertoire`)}
      />
    </>
  );
}

/** /openings/practice — whole-line practice of due opening moves (until W3). */
export function PracticePage({ isOwner }: { isOwner: boolean }) {
  return (
    <div className="repertoire-tab">
      <OpeningsTabs />
      <OpeningPractice isOwner={isOwner} />
    </div>
  );
}
