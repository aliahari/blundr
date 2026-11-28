import type { CourseConflict } from '../../types';

/** Asks before a course replaces moves already in your repertoire (a 409 from the server). */
export default function ConflictDialog({
  conflicts, busy, onNo, onYes,
}: { conflicts: CourseConflict[]; busy: boolean; onNo: () => void; onYes: () => void }) {
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal">
        <h4>Replace part of your repertoire?</h4>
        {conflicts.map((c) => (
          <p key={c.position_key}>
            This course plays {c.course_san} instead of your {c.yours_san}. Replace it?{' '}
            {c.removed_below} of your moves below {c.yours_san} would be removed.
          </p>
        ))}
        <div className="modal-actions">
          <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={onNo}>No</button>
          <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={onYes}>Yes, replace</button>
        </div>
      </div>
    </div>
  );
}
