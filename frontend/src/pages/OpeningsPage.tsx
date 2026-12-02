import { useCallback, useEffect, useState } from 'react';
import { Navigate, NavLink, Outlet, useNavigate, useOutletContext, useParams } from 'react-router-dom';
import { getCourses, getCourseSummary } from '../services/api';
import type { Color, CourseOut, CourseSummary } from '../types';
import ColourHome from '../components/repertoire/ColourHome';
import CourseView from '../components/repertoire/CourseView';
import OverviewView from '../components/repertoire/OverviewView';
import OpeningPractice from '../components/OpeningPractice';

/**
 * Openings (specs/features/app-structure): a page per colour with its courses,
 * a course (Review its variations, then Learn new ones: course-openings.md),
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
  if (!color) return <Navigate to="/openings/white" replace />;
  return (
    <div className="repertoire-tab">
      <OpeningsTabs />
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

/** /openings/:color/courses/:courseId — one course: Review first, then Learn. */
export function CoursePage() {
  const color = useColor()!;
  const isOwner = useIsOwner();
  const { courseId } = useParams();
  const navigate = useNavigate();
  const [course, setCourse] = useState<CourseOut | null>(null);
  const [summary, setSummary] = useState<CourseSummary | null>(null);
  const [reviewing, setReviewing] = useState(false);
  const [reviewed, setReviewed] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setCourse(null);
    setSummary(null);
    setReviewing(false);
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

  const reviewDone = useCallback((linesDone: number) => {
    setReviewing(false);
    setReviewed(linesDone);
    if (course) getCourseSummary(course.id).then(setSummary).catch(() => undefined);
  }, [course]);

  if (error) {
    return (
      <>
        <BackToColour color={color} />
        <div className="error-message">{error}</div>
      </>
    );
  }
  if (!course || !summary) return <div className="status-message"><p>Loading the course…</p></div>;

  if (reviewing) {
    return (
      <div className="course-review">
        <div className="course-section-head">
          <h3>Review · {course.name}</h3>
          <button type="button" className="link-button" onClick={() => reviewDone(0)}>Stop reviewing</button>
        </div>
        <OpeningPractice isOwner={isOwner} courseId={course.id} onEmpty={reviewDone} />
      </div>
    );
  }

  const due = summary.due_variations;
  return (
    <div className="course-page">
      {due > 0 ? (
        <section className="colour-home-block course-review-block">
          <h3>Review</h3>
          <p>
            {due} variation{due === 1 ? '' : 's'} to review: play each from the start, your moves from memory.
          </p>
          <button type="button" className="btn btn-primary" onClick={() => setReviewing(true)}>
            Review {due} variation{due === 1 ? '' : 's'}
          </button>
        </section>
      ) : reviewed !== null && (
        <p className="detail-message" role="status">
          {reviewed > 0 ? `${reviewed} variation${reviewed === 1 ? '' : 's'} reviewed. ` : ''}
          Nothing left to review in this course.
        </p>
      )}
      <section className="course-learn">
        <h3 className="course-learn-head">
          Learn a new variation
          <span className="colour-home-note">
            {' '}· {summary.learned_moves} moves learned, {summary.mastered_moves} mastered
            {summary.new_variations > 0 ? ` · ${summary.new_variations} new` : ''}
          </span>
        </h3>
        <CourseView key={course.id} course={course} onExit={() => navigate(`/openings/${color}`)} />
      </section>
    </div>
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
