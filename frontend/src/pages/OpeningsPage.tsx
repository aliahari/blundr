import { useCallback, useEffect, useState } from 'react';
import {
  Navigate, NavLink, Outlet, useLocation, useMatch, useNavigate, useOutletContext, useParams,
} from 'react-router-dom';
import { getCourses, getCourseSummary } from '../services/api';
import type { Color, CourseOut, CourseSummary } from '../types';
import ColourHome from '../components/repertoire/ColourHome';
import CourseView from '../components/repertoire/CourseView';
import OverviewView from '../components/repertoire/OverviewView';
import OpeningPractice from '../components/OpeningPractice';

/**
 * Openings (specs/features/app-structure): a page per colour with its courses,
 * a course's home with its Review and Learn screens (course-review-learn.md),
 * and the repertoire overview (course lines only).
 */

const COLORS: Color[] = ['white', 'black'];
const colorName = (c: Color) => (c === 'white' ? 'White' : 'Black');

/** The colour from the URL, or null when it isn't one. */
function useColor(): Color | null {
  const { color } = useParams();
  return COLORS.includes(color as Color) ? (color as Color) : null;
}

/** Whether the signed-in user is the owner (they can edit explanations). */
const useIsOwner = () => useOutletContext<{ isOwner: boolean }>().isOwner;

function BackToColour({ color }: { color: Color }) {
  return (
    <NavLink to={`/openings/${color}`} className="link-button colour-back">
      ← {colorName(color)} openings
    </NavLink>
  );
}

const tabClass = ({ isActive }: { isActive: boolean }) => `tab ${isActive ? 'tab-active' : ''}`;

/** The tabs above every Openings page: one per colour. */
function OpeningsTabs() {
  return (
    <div className="repertoire-head">
      <nav className="learn-tabs" aria-label="Openings">
        {COLORS.map((c) => (
          <NavLink key={c} to={`/openings/${c}`} className={tabClass}>With {colorName(c)}</NavLink>
        ))}
      </nav>
    </div>
  );
}

/** Every page under /openings/:color. */
export function OpeningsLayout({ isOwner }: { isOwner: boolean }) {
  const color = useColor();
  // A course's Review and Learn screens are about that course alone: no colour tabs
  const courseScreen = useMatch('/openings/:color/courses/:courseId/:screen');
  if (!color) return <Navigate to="/openings/white" replace />;
  return (
    <div className="repertoire-tab">
      {!courseScreen && <OpeningsTabs />}
      <Outlet context={{ isOwner }} />
    </div>
  );
}

/** /openings/:color — the colour page and its courses. */
export function OpeningsColourPage() {
  const color = useColor()!;
  const isOwner = useIsOwner();
  const navigate = useNavigate();
  return (
    <ColourHome
      key={color}
      color={color}
      onStart={(course) => navigate(`/openings/${color}/courses/${course.id}`)}
      onOverview={() => navigate(`/openings/${color}/repertoire`)}
      isOwner={isOwner}
    />
  );
}

/** The course in the URL with its counts, or an error when it isn't the user's. */
function useCourse() {
  const color = useColor()!;
  const { courseId } = useParams();
  const [course, setCourse] = useState<CourseOut | null>(null);
  const [summary, setSummary] = useState<CourseSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setCourse(null);
    setSummary(null);
    setError(null);
    getCourses(color)
      .then(async (courses) => {
        if (cancelled) return;
        const found = courses.find((c) => String(c.id) === courseId);
        if (!found) {
          setError("That course isn't one of yours.");
          return;
        }
        const counts = await getCourseSummary(found.id);
        if (cancelled) return;
        setCourse(found);
        setSummary(counts);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load the course.");
      });
    return () => { cancelled = true; };
  }, [color, courseId]);

  return { color, course, summary, error };
}

/** What a course screen shows while its course loads, or when it can't. */
function CourseLoading({ color, error }: { color: Color; error: string | null }) {
  if (error) {
    return (
      <>
        <BackToColour color={color} />
        <div className="error-message">{error}</div>
      </>
    );
  }
  return <div className="status-message"><p>Loading the course…</p></div>;
}

/**
 * /openings/:color/courses/:courseId — a course's home: its progress, Review
 * (with the due count) and Learn, each on its own screen (course-review-learn C3).
 */
export function CoursePage() {
  const { color, course, summary, error } = useCourse();
  const navigate = useNavigate();
  const location = useLocation();
  const reviewed = (location.state as { reviewed?: number } | null)?.reviewed;

  if (!course || !summary) return <CourseLoading color={color} error={error} />;

  const due = summary.due_variations;
  return (
    <div className="course-page">
      <BackToColour color={color} />
      <section className="colour-home-block course-home">
        <h3>{course.name}</h3>
        <p className="colour-home-note">
          {summary.learned_moves} moves learned, {summary.mastered_moves} mastered
          {summary.new_variations > 0
            ? ` · ${summary.new_variations} new variation${summary.new_variations === 1 ? '' : 's'}` : ''}
        </p>
        {reviewed !== undefined && due === 0 && (
          <p className="detail-message" role="status">
            {reviewed > 0 ? `${reviewed} variation${reviewed === 1 ? '' : 's'} reviewed. ` : ''}
            Nothing left to review in this course.
          </p>
        )}
        <div className="course-home-actions">
          <button type="button" className="btn btn-primary" disabled={due === 0}
            onClick={() => navigate('review')}>
            Review <span className="count-badge">{due}</span>
          </button>
          <button type="button" className="btn btn-secondary" onClick={() => navigate('learn')}>
            Learn
          </button>
        </div>
      </section>
    </div>
  );
}

/** /openings/:color/courses/:courseId/review — line review of this course. */
export function CourseReviewPage() {
  const { color, course, error } = useCourse();
  const isOwner = useIsOwner();
  const navigate = useNavigate();
  const home = useCallback((reviewed: number) => {
    navigate('..', { relative: 'path', replace: true, state: { reviewed } });
  }, [navigate]);

  if (!course) return <CourseLoading color={color} error={error} />;
  return (
    <div className="course-review">
      <div className="course-section-head">
        <h3>Review · {course.name}</h3>
        <button type="button" className="link-button" onClick={() => home(0)}>Stop reviewing</button>
      </div>
      <OpeningPractice isOwner={isOwner} courseId={course.id} onEmpty={home} />
    </div>
  );
}

/** /openings/:color/courses/:courseId/learn — the course board. */
export function CourseLearnPage() {
  const { color, course, error } = useCourse();
  const navigate = useNavigate();

  if (!course) return <CourseLoading color={color} error={error} />;
  return (
    <section className="course-learn">
      <h3 className="course-learn-head">Learn · {course.name}</h3>
      <CourseView key={course.id} course={course} exitLabel="Course home"
        onExit={() => navigate('..', { relative: 'path' })} />
    </section>
  );
}

/** /openings/:color/repertoire — the overview of your course lines. */
export function RepertoirePage() {
  const color = useColor()!;
  return (
    <>
      <BackToColour color={color} />
      <OverviewView key={color} color={color} />
    </>
  );
}
