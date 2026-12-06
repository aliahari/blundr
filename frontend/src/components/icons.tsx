import type { ReactNode } from 'react';

/**
 * Small line-icon set matching the design system. Each icon is a plain SVG
 * that inherits color from its containing element (currentColor), sized via
 * the `size` prop so one component works at every scale the design uses
 * (24px nav tabs, 16-18px buttons, 14px compact toggle buttons).
 */
interface IconProps {
  size?: number;
}

const stroke = (size: number, children: ReactNode) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}>
    {children}
  </svg>
);

export const IconSave = ({ size = 16 }: IconProps) => stroke(size, <>
  <path d="M5 4h11l3 3v13H5z" strokeLinejoin="round" />
  <path d="M8 4v6h8V4M8 14h8v6H8z" strokeLinejoin="round" />
</>);

export const IconEye = ({ size = 16 }: IconProps) => stroke(size, <>
  <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z" strokeLinejoin="round" />
  <circle cx="12" cy="12" r="3" />
</>);

export const IconRefresh = ({ size = 16 }: IconProps) => stroke(size, <>
  <path d="M4 12a8 8 0 0 1 14-5.3M20 12a8 8 0 0 1-14 5.3" strokeLinecap="round" />
  <path d="M18 3v4h-4M6 21v-4h4" strokeLinecap="round" strokeLinejoin="round" />
</>);

export const IconSpinner = ({ size = 16 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} className="icon-spin">
    <circle cx="12" cy="12" r="9" strokeDasharray="14 8" strokeLinecap="round" />
  </svg>
);

export const IconLogout = ({ size = 16 }: IconProps) => stroke(size, <>
  <path d="M9 21H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h4" strokeLinecap="round" strokeLinejoin="round" />
  <path d="M16 17l5-5-5-5M21 12H9" strokeLinecap="round" strokeLinejoin="round" />
</>);

export const IconCheck = ({ size = 16 }: IconProps) => stroke(size,
  <path d="M20 6 9 17l-5-5" strokeLinecap="round" strokeLinejoin="round" />
);

export const IconArrowLeft = ({ size = 16 }: IconProps) => stroke(size,
  <path d="M19 12H5M11 6l-6 6 6 6" strokeLinecap="round" strokeLinejoin="round" />
);

export const IconStar = ({ size = 16 }: IconProps) => stroke(size,
  <path d="M12 3l2.4 5.8L21 9.3l-4.5 4.4 1.1 6.3-5.6-3-5.6 3 1.1-6.3L3 9.3l6.6-.5z" strokeLinejoin="round" />
);

export const IconArrowRight = ({ size = 16 }: IconProps) => stroke(size,
  <path d="M5 12h14M13 6l6 6-6 6" strokeLinecap="round" strokeLinejoin="round" />
);

// One filled icon per part of the app (redesign/design.md), in currentColor.
const filled = (size: number, children: ReactNode) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    {children}
  </svg>
);

export const IconHome = ({ size = 24 }: IconProps) => filled(size,
  <path d="M10.7 3.6a2 2 0 0 1 2.6 0l6.5 5.6a2 2 0 0 1 .7 1.500V19a2 2 0 0 1-2 2h-3a1 1 0 0 1-1-1v-4a1 1 0 0 0-1-1h-3a1 1 0 0 0-1 1v4a1 1 0 0 1-1 1h-3a2 2 0 0 1-2-2v-8.3a2 2 0 0 1 .7-1.5z" />
);

// A line that branches
export const IconOpenings = ({ size = 24 }: IconProps) => filled(size, <>
  <circle cx="6" cy="5" r="3" />
  <circle cx="6" cy="19" r="3" />
  <circle cx="18" cy="9" r="3" />
  <path d="M5 6h2v12H5zM17 10h2c0 4-3 6-7 6H7v-2h5c3 0 5-1.400 5-4z" />
</>);

export const IconTactics = ({ size = 24 }: IconProps) => filled(size,
  <path d="M13.6 2.2 4.8 13a1 1 0 0 0 .8 1.6H11l-1 6.600c-.1.9 1 1.4 1.6.7l8.700-10.8a1 1 0 0 0-.8-1.600H14l1.300-6.500c.2-.9-1.100-1.500-1.700-.8z" />
);

export const IconEndgames = ({ size = 24 }: IconProps) => filled(size,
  <path d="M5 3a1 1 0 0 1 2 0v.5c3.500-1.500 5.500 1.5 9 1.2 1-.1 2-.4 2.700-.8.6-.3 1.3.1 1.3.8v9c0 .4-.2.700-.500.900-4.500 2.5-7-1.200-12.500.700V21a1 1 0 0 1-2 0z" />
);

// A compass
export const IconStrategy = ({ size = 24 }: IconProps) => filled(size,
  <path fillRule="evenodd" d="M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20zm4.500 5.500-6.200 2.800-2.800 6.200 6.200-2.800zM12 10.8a1.200 1.200 0 1 1 0 2.4 1.200 1.200 0 0 1 0-2.400z" />
);

// A clock with an arrow coming round again
export const IconWoodpecker = ({ size = 24 }: IconProps) => filled(size, <>
  <path d="M12 3a9 9 0 1 1-8.900 10.400 1.300 1.300 0 0 1 2.600-.400A6.400 6.4 0 1 0 7.600 7.400L9.500 9.300H3V2.8l2.800 2.800A9 9 0 0 1 12 3z" />
  <path d="M11 8a1 1 0 0 1 2 0v3.600l2.3 1.4a1 1 0 0 1-1 1.700l-2.8-1.7a1 1 0 0 1-.500-.8z" />
</>);

export const IconTrain = ({ size = 24 }: IconProps) => filled(size,
  <path d="M7 5.2c0-1.500 1.600-2.400 2.900-1.6l10 6.8a1.900 1.900 0 0 1 0 3.200l-10 6.8c-1.300.8-2.900-.1-2.900-1.6z" />
);

export const IconProgress = ({ size = 24 }: IconProps) => filled(size, <>
  <rect x="3" y="12" width="4.500" height="9" rx="1.5" />
  <rect x="9.750" y="3" width="4.500" height="18" rx="1.5" />
  <rect x="16.500" y="8" width="4.500" height="13" rx="1.5" />
</>);

export const IconLearn = ({ size = 24 }: IconProps) => stroke(size, <>
  <path d="M4 19.5V6a2 2 0 0 1 2-2h8l6 6v9.5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z" strokeLinejoin="round" />
  <path d="M14 4v5a1 1 0 0 0 1 1h5" strokeLinejoin="round" />
  <path d="M8 13h8M8 16.5h5" strokeLinecap="round" />
</>);

// A line that branches: the repertoire's move tree.
export const IconRepertoire = ({ size = 24 }: IconProps) => stroke(size, <>
  <circle cx="6" cy="5" r="2" />
  <circle cx="6" cy="19" r="2" />
  <circle cx="18" cy="12" r="2" />
  <path d="M6 7v10M6 10c0 2 2 2 4 2h6" strokeLinecap="round" />
</>);

export const IconBullet = ({ size = 14 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24"><circle cx="12" cy="12" r="6" fill="currentColor" /></svg>
);

export const IconBlitz = ({ size = 14 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24"><polygon points="13,2 4,14 11,14 9,22 20,10 12,10" fill="currentColor" /></svg>
);

export const IconRapid = ({ size = 14 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}>
    <circle cx="12" cy="12" r="9" />
    <line x1="12" y1="12" x2="12" y2="7" strokeLinecap="round" />
    <line x1="12" y1="12" x2="16" y2="13" strokeLinecap="round" />
  </svg>
);

export const IconClassical = ({ size = 14 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}>
    <rect x="5" y="5" width="14" height="14" rx="2" />
  </svg>
);

export const IconCorrespondence = ({ size = 14 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}>
    <rect x="3" y="5" width="18" height="14" rx="2" />
    <path d="M4 7l8 6 8-6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
);

/**
 * The Lichess logo, only for referring to lichess.org (its licence: lila's
 * COPYING.md, public/logo, by sadsnake1). Path from lichess-favicon.svg,
 * drawn in currentColor.
 */
export const IconLichess = ({ size = 16 }: IconProps) => (
  <svg width={size} height={size} viewBox="0 0 50 50" aria-hidden="true">
    <path fill="currentColor" stroke="currentColor" strokeLinejoin="round"
      d="M38.956.5c-3.53.418-6.452.902-9.286 2.984C5.534 1.786-.692 18.533.68 29.364 3.493 50.214 31.918 55.785 41.329 41.7c-7.444 7.696-19.276 8.752-28.323 3.084S-.506 27.392 4.683 17.567C9.873 7.742 18.996 4.535 29.03 6.405c2.43-1.418 5.225-3.22 7.655-3.187l-1.694 4.86 12.752 21.37c-.439 5.654-5.459 6.112-5.459 6.112-.574-1.47-1.634-2.942-4.842-6.036-3.207-3.094-17.465-10.177-15.788-16.207-2.001 6.967 10.311 14.152 14.04 17.663 3.73 3.51 5.426 6.04 5.795 6.756 0 0 9.392-2.504 7.838-8.927L37.4 7.171z" />
  </svg>
);
