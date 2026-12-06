/** The knight badge, with the "Blundr" wordmark beside it. public/favicon.svg is the same badge. */
const KNIGHT = 'M10.8 2 12 4c3.4.3 6 2.600 6.400 6 .3 2.700-.4 5-1.4 7.3H8.600c.4-2.800 3.400-3.700 4-6.600-1.100.6-2.200.7-3.300.3l-1.700 1.500c-.6.4-1.3.5-1.9.2l-1.200-.7a1.4 1.4 0 0 1-.6-1.900C5.500 6.900 7.200 5 9.500 4.300zM8 18.300h10a1.500 1.500 0 0 1 1.500 1.500V21h-13v-1.2A1.500 1.500 0 0 1 8 18.300z';

export default function Logo({ size = 32, wordmark = false }: { size?: number; wordmark?: boolean }) {
  return (
    <span className="logo">
      <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
        <rect width="32" height="32" rx="9" fill="var(--md-sys-color-primary)" />
        <path d={KNIGHT} transform="translate(4 4.500)" fill="var(--md-sys-color-on-primary)" />
      </svg>
      {wordmark && <span className="logo-word">Blundr</span>}
    </span>
  );
}
