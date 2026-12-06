import { useCallback, useEffect, useState } from 'react';
import {
  Navigate, NavLink, Outlet, useMatch, useNavigate, useOutletContext, useParams,
} from 'react-router-dom';
import { getCourses } from '../services/api';
import type { Color, CourseOut } from '../types';
import ColourHome from '../components/repertoire/ColourHome';
import CourseVariations from '../components/repertoire/CourseVariations';
import CourseView from '../components/repertoire/CourseView';
import OverviewView from '../components/repertoire/OverviewView';
import OpeningPractice from '../components/OpeningPractice';

/**
 * Openings (specs/features/app-structure): a page per colour with its courses,
 * a course's Review and Learn screens (course-review-learn.md), opened from the colour page,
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
      onStart={(course, screen) => navigate(`/openings/${color}/courses/${course.id}/${screen}`)}
      onOverview={() => navigate(`/openings/${color}/repertoire`)}
      isOwner={isOwner}
    />
  );
}

/** The course in the URL, or an error when it isn't the user's. */
function useCourse() {
  const color = useColor()!;
  const { courseId } = useParams();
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

  return { color, course, error };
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
 * /openings/:color/courses/:courseId — no screen of its own: the colour page
 * lists each course with its Review and Learn, so an old link goes there.
 */
export function CoursePage() {
  const color = useColor()!;
  return <Navigate to={`/openings/${color}`} replace />;
}

/** /openings/:color/courses/:courseId/review — line review of this course. */
export function CourseReviewPage() {
  const { color, course, error } = useCourse();
  const isOwner = useIsOwner();
  const navigate = useNavigate();
  const home = useCallback(() => {
    navigate(`/openings/${color}`, { replace: true });
  }, [navigate, color]);

  if (!course) return <CourseLoading color={color} error={error} />;
  return (
    <div className="course-review">
      <div className="course-section-head">
        <h3>Review · {course.name}</h3>
        <button type="button" className="link-button" onClick={home}>Stop reviewing</button>
      </div>
      <OpeningPractice isOwner={isOwner} courseId={course.id} onEmpty={home} linesDue={course.due} />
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
      <CourseView key={course.id} course={course}
        onExit={() => navigate(`/openings/${color}`)} />
    </section>
  );
}

/** /openings/:color/courses/:courseId/variations — how each variation met your games. */
export function CourseVariationsPage() {
  const { color, course, error } = useCourse();
  if (!course) return <CourseLoading color={color} error={error} />;
  return (
    <section className="course-variations">
      <BackToColour color={color} />
      <h3>Variations · {course.name}</h3>
      <CourseVariations course={course} />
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
