/** Temporary stub until the redesign's Part 2 merges; the real mascot replaces this file. */
export type KnightPose = 'waving' | 'thinking' | 'pointing' | 'celebrating' | 'asleep';

export default function Knight({ size = 120, className }: { pose: KnightPose; size?: number; className?: string }) {
  return <svg aria-hidden="true" width={size} height={size} className={className} />;
}
