import type { CourseConflict } from '../../types';

/** "2.Nf3" for a White move, "2...Nf6" for Black, `ply` moves from the start. */
const numbered = (ply: number, san: string) => `${Math.floor(ply / 2) + 1}${ply % 2 === 0 ? '.' : '...'}${san}`;

/** Asks before a course replaces moves already in your repertoire (a 409 from the server). */
export default function ConflictDialog({
  conflicts, busy, onNo, onYes,
}: { conflicts: CourseConflict[]; busy: boolean; onNo: () => void; onYes: () => void }) {
  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true">
      <div className="modal">
        <h4>Replace part of your repertoire?</h4>
        {conflicts.map((c) => {
          const yours = numbered(c.ply, c.yours_san);
          return (
            <p key={c.position_key}>
              This course plays {numbered(c.ply, c.course_san)} instead of your {yours}. Replace it?{' '}
              {c.removed_below} of your moves below {yours} would be removed.
            </p>
          );
        })}
        <div className="modal-actions">
          <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={onNo}>No</button>
          <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={onYes}>Yes, replace</button>
        </div>
      </div>
    </div>
  );
}
