/**
 * Every colour drawn on a board, the only hard-coded colours in the app. The
 * board is sage in both themes, so none of these change with the theme.
 */
export const BOARD_LIGHT = '#dfe9d8';
export const BOARD_DARK = '#6f9a78';

// Square highlights, drawn over the squares
export const SELECTED_SQUARE = 'rgba(247, 201, 49, 0.7)';
export const LAST_MOVE_SQUARE = 'rgba(247, 201, 49, 0.45)';
/** The dot or ring on a square the selected piece can move to. */
export const TARGET_MARK = 'rgba(16, 42, 24, 0.4)';
export const RIGHT_SQUARE = 'rgba(25, 150, 55, 0.7)';
export const WRONG_SQUARE = 'rgba(211, 55, 55, 0.65)';
export const ALSO_GOOD_SQUARE_COLOR = 'rgba(45, 105, 220, 0.6)';

// Arrows (react-chessboard draws them at part opacity, so they're dark)
export const RIGHT_ARROW = '#0f5c23';
export const WRONG_ARROW = '#c62828';
export const NEUTRAL_ARROW = '#1f4f9e';
export const VIEWED_ARROW = '#b26a00';
