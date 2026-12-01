// Game types
export type GameType = 'all' | 'bullet' | 'blitz' | 'rapid' | 'classical' | 'correspondence' | 'standard';

// Period types
export type Period = '1month' | '3months' | '1year' | 'alltime';

// Player result
export type PlayerResult = 'win' | 'loss' | 'draw' | null;

// API Response Types
export interface PlayerInfo {
  id: string; // Canonical Lichess user ID (lowercase, stable identifier)
  name: string;
  rating: number | null;
  color: 'white' | 'black';
  result: PlayerResult;
}

export interface GameResponse {
  id: string;
  game_date: string; // Date in YYYY-MM-DD format
  created_at: number; // Unix timestamp in milliseconds
  white: PlayerInfo;
  black: PlayerInfo;
  result: string; // '1-0', '0-1', '1/2-1/2', '*'
  pgn: string;
  time_control: string;
  end_status: string;
  moves: string[];
  initial_fen: string;
}

export interface GameListResponse {
  games: GameResponse[];
  total: number;
  username: string;
  date_range: {
    start: string;
    end: string;
  };
}

export interface GameRequest {
  username: string;
  start_date: string; // YYYY-MM-DD
  end_date: string; // YYYY-MM-DD
  max_games?: number;
  game_type?: GameType;
}

// Form state
export interface FormState {
  username: string;
  period: Period;
  gameType: GameType;
}

// UI State
export type AppState = 'idle' | 'loading' | 'success' | 'error';

// --- Auth ---

export interface UserInfo {
  id: number;
  username: string;
  lichess_username: string | null;
  display_name: string | null;
  avatar_url: string | null;
  is_owner: boolean;
  lichess_connected: boolean; // false: the Lichess sign-in ended, sign in again
}

// --- Settings ---

export interface SettingsInfo {
  username: string;
  display_name: string | null;
  avatar_url: string | null;
  lichess_username: string | null;
  sync_game_types: string[];
  sync_days_back: number;
  max_new_per_day: number;
}

export type SettingsUpdate = Partial<Omit<SettingsInfo, 'username' | 'lichess_username'>>;

// --- Stats ---

export interface StatsOverview {
  games_analyzed: number;
  total_blunders: number;
  blunders_mastered: number;
  due_now: number;
  reviews_done: number;
}

export interface TimelinePoint {
  date: string;
  games: number;
  blunders: number;
  reviews: number;
  mastered_pct: number | null;
}

export type RatePhase = 'all' | 'opening' | 'middlegame' | 'endgame';

/** One week of the blunder rate (blunders per 100 of the user's moves). */
export interface BlunderRatePoint {
  week: string; // Monday the week starts on, YYYY-MM-DD
  games: number; // games with move data that week
  user_moves: number;
  blunders: number;
  rate: number | null; // null when there were no moves to count
}

export interface RepertoireDepthPoint {
  week: string; // Monday the week starts on, YYYY-MM-DD
  games: number; // games that reached a prepared position on your turn
  left: number; // of those, games where you played another move
  left_pct: number | null; // left / games, in %; null without games
}

// --- Analysis ---

export interface AnalysisStatus {
  state: 'idle' | 'running' | 'done' | 'error' | 'skipped';
  games_total: number;
  games_done: number;
  blunders_found: number;
  error: string | null;
  last_synced_at?: string | null;
  // Tactics found in games not yet checked: its own job after a sync (03-tactics)
  tactics_total?: number;
  tactics_done?: number;
  tactics_running?: boolean;
}

export interface RefutationLinePly {
  move_uci: string;
  move_san: string;
  win_prob: number;
}

export interface BlunderInfo {
  id: number;
  game_lichess_id: string;
  played_at: string;
  user_color: 'white' | 'black';
  opponent: string;
  ply: number;
  fen_before: string;
  move_played_san: string;
  move_played_uci: string;
  best_move_san: string;
  best_move_uci: string;
  refutation_san: string | null;
  refutation_uci: string | null;
  eval_before_cp: number;
  eval_after_cp: number;
  win_prob_before: number;
  win_prob_after: number;
  win_prob_drop: number;
  refutation_line: RefutationLinePly[]; // follows move_played
  best_line: RefutationLinePly[]; // follows best_move; empty on pre-existing blunders
}

// --- Reviews ---

/** A review card as the API sends it. `kind` says what training item it
 * drills, and only that kind's payload is set. */
export interface ReviewCardInfo {
  card_id: number;
  kind: string;
  card_type: string;
  step: number; // which move of the item's line; 0 for every kind so far
  due_at: string;
  repetitions: number;
  lapses: number;
  blunder?: BlunderInfo | null;
  opening?: OpeningCardPayload | null;
  deviation?: DeviationCardPayload | null;
}

// --- Openings (Phase 2) ---

export type Color = 'white' | 'black';

export interface OpeningLabel {
  eco: string;
  name: string;
}

export interface ExplanationInfo {
  id: number;
  position_key: string;
  move_uci: string;
  source: 'owner' | 'claude';
  their_move: string | null;   // what the opponent's last move does; null before it (or old text)
  why_this_move: string;
  plan: string;
  pawn_structure: string | null;  // only in explanations written before the three-part form
  model: string | null;
}

export interface OpeningCardPayload {
  color: Color;
  line: string[]; // SAN from the start position to the card's position
  fen: string;
  answer_uci: string;
  answer_san: string;
  opening: OpeningLabel | null;
  theory_line: string | null;
  explanation: ExplanationInfo | null;
}

export interface DeviationCardPayload {
  color: Color;
  line: string[]; // SAN from the start to the opponent's mistake, inclusive
  fen: string;
  opponent_move_san: string;
  answer_uci: string;
  answer_san: string;
  opening: OpeningLabel | null;
  lichess_game_id: string;
  played_at: string;
}

/** An opening or punish card: both are "find the move after this line". */
export interface LineReviewCard extends ReviewCardInfo {
  kind: 'opening' | 'deviation';
}

export const isLineCard = (card: ReviewCardInfo): card is LineReviewCard =>
  (card.kind === 'opening' && card.opening != null) ||
  (card.kind === 'deviation' && card.deviation != null);

export interface RepertoireEntry {
  position_key: string;
  move_uci: string;
  move_san: string;
  parent_key: string | null;
  source: 'games' | 'manual';
  opening: OpeningLabel | null;
  card_id: number | null;
}

export interface RepertoireChange {
  accepted: RepertoireEntry[];
  removed: number;
  next: BuilderNext | null; // the builder's next step, after a pick
}

// --- The step-by-step builder (specs/features/02-openings/repertoire-builder.md) ---

export interface BuilderGap {
  line: string[];
  line_san: string[];
  fen: string;
  key: string;
  likelihood: number | null; // share of your games at your level that reach it
  last_reply_san: string | null;
  last_share: number | null;
  my_games: number;
  opening: OpeningLabel | null;
  candidates: CandidateRow[];
  engine_busy: boolean;
}

export interface BuilderNext {
  gap: BuilderGap | null; // null: everything up to this depth is prepared
  prepared: number;
  left: number;
  depth: number; // up to move N
  source: 'lichess' | 'masters';
  reconnect: boolean;
}

export const BUILDER_DEPTHS = [4, 6, 8, 10, 12] as const;

/** One move of a line being practised. */
export interface LineMove {
  uci: string;
  san: string;
  by: 'user' | 'opponent';
  fen_before: string;
  card_id: number | null;
  graded: boolean; // due now; otherwise played for context
  new: boolean; // first time: shown with its explanation before you play it
  explanation: ExplanationInfo | null;
}

/** A whole line, from the start to the end of one branch of your repertoire. */
export interface LinePractice {
  color: Color;
  title: string | null;
  moves: LineMove[];
}

/** A colour's page: how much is built, and how much is learned. */
export interface RepertoireSummary {
  completion: number | null;
  depth: number;
  saved: number;
  cards: number;
  mastered: number;
  mastered_pct: number | null;
  due: number; // seen before and due again
  new: number; // never reviewed
}

// --- Repertoire graph (specs/features/02-openings/repertoire-graph.md) ---

export type GraphMark = 'you_left_theory';
export type TheorySource = 'masters' | 'dataset';

export interface GraphNode {
  key: string;
  user_to_move: boolean;
  games: number;
  ply: number;
  parent: string | null; // spanning-tree parent; the line is rebuilt from these
  opening: OpeningLabel | null;
  mark: GraphMark | null;
  folded: number;
}

export interface GraphEdge {
  parent: string;
  child: string;
  uci: string;
  san: string;
  games: number;
  w: number;
  d: number;
  l: number;
  master_games: number;
  theory: boolean;
  repertoire: boolean;
  transposition: boolean;
}

export interface RepertoireGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  todo: string[];
  theory_source: TheorySource;
  avg_moves_in_repertoire: number | null;
  empty_repertoire: boolean;
  gaps: string[]; // positions the builder would ask for up to your depth
  thin: string[]; // positions rarely reached at your level
}

export interface CandidateRow {
  uci: string;
  san: string;
  engine_rank: number | null;
  eval_cp: number | null;
  master_games: number;
  master_share: number | null; // of the master games here
  master_score: number | null; // points per game for the side to move
  games: number;
  share: number | null; // of your moves here
  score: number | null; // points per game from your side
  theory: boolean;
  level_share: number | null; // of games at your level here (Lichess)
  level_score: number | null; // points per game for the side to move, at your level
  level_win?: number | null; // results at your level for the side to move
  level_draw?: number | null;
  level_loss?: number | null;
  opening?: OpeningLabel | null; // the opening the move leads to
}

export interface ReplyChoice {
  uci: string;
  san: string;
  opening: OpeningLabel | null;
  share: number;
  likelihood: number | null; // how often you reach the position after it
  completion: number | null; // how much below it you've prepared
  in_scope: boolean;
  answered: boolean;
}

/** One position in the builder's navigator. */
export interface ExplorePosition {
  line: string[];
  line_san: string[];
  fen: string;
  key: string;
  user_to_move: boolean;
  opening: OpeningLabel | null;
  likelihood: number | null;
  completion: number | null;
  depth: number;
  prepared: number;
  left: number;
  source: 'lichess' | 'masters';
  reconnect: boolean;
  repertoire_move: string | null;
  pick_blocked_at: string[] | null;
  replies: ReplyChoice[];
  candidates: CandidateRow[];
  engine_busy: boolean;
}

export interface ReplyRow {
  uci: string;
  san: string;
  games: number;
  share: number;
  score: number | null;
  master_share: number | null;
  theory: boolean;
  answer_san: string | null;
  in_games: boolean;
}

export interface PositionPanel {
  key: string;
  fen: string;
  line_san: string[];
  user_to_move: boolean;
  opening: OpeningLabel | null;
  games: number;
  repertoire_move: { uci: string; san: string } | null;
  candidates: CandidateRow[];
  replies: ReplyRow[];
  answered_pct: number | null;
  pick_blocked_at: string[] | null;
  theory_source: TheorySource;
  engine_busy: boolean;
  usual_move_note: string | null;
}

export interface DeviationInfo {
  game_id: number;
  lichess_game_id: string;
  played_at: string;
  ply: number;
  side: 'user' | 'opponent';
  position_key: string;
  expected_uci: string | null;
  played_uci: string;
  punish_uci: string | null;
  played_was_theory: boolean;
}

export type ReviewGrade = 'again' | 'good' | 'easy';

export interface ReviewStats {
  due_now: number;
  new_remaining_today: number;
  total_cards: number;
  total_blunders: number;
}

// --- Opening courses ---

export interface NamedLine {
  eco: string;
  name: string;
  family: string;
  sans: string[];
}

export interface SuggestedFamily {
  family: string;
  games: number;
  prepared: number | null; // 0..1; null when nothing to prepare
  line: NamedLine;
}

/** A variation with a new move, replayed until it has `needed` clean runs in a row. */
export interface Drill {
  line: string[]; // uci from the start
  clean_runs: number;
  needed: number;
}

export interface CourseOut {
  id: number;
  color: Color;
  name: string;
  eco: string;
  depth: number;
  done: number;
  total: number;
  finished: boolean;
  drill: Drill | null; // a resumed course opens in its drill
}

export interface CourseConflict {
  position_key: string;
  yours_san: string;
  course_san: string;
  removed_below: number;
  ply: number; // moves before the conflicting position
}

export interface CourseStep {
  kind: 'yours' | 'theirs' | 'end';
  fen: string; // the position before the move
  move_uci: string | null;
  move_san: string | null;
  known: boolean;
  on_spine: boolean;
  share: number | null;
  explanation: ExplanationInfo | null;
  their_move: string | null; // why the opponent played theirs: the reply about to play, or the one just played
  why: string;
  options: CandidateRow[];
  done: number;
  total: number;
  finished: boolean;
  drill: Drill | null; // while a variation is being replayed
  opening: OpeningLabel | null; // the deepest named opening reached by `fen`
}

// --- Tactics (specs/features/03-tactics, D7) ---

export type TacticCardType = 'find' | 'spot' | 'avoid';

/** One ply of a tactic being practised. */
export interface TacticMove {
  uci: string;
  san: string;
  by: 'trainee' | 'other'; // other: played automatically
  fen_before: string;
  card_id: number | null; // the trainee's card for this step (null for the other side)
  graded: boolean; // due now: the answer is graded; otherwise played for context
  accepted: string[] | null; // UCIs accepted on a trainee move (null for the other side)
}

/** One tactic and card type to practise: find / spot as the whole line, avoid as one move. */
export interface TacticPractice {
  tactic_id: number;
  card_type: TacticCardType;
  trainee_color: Color;
  start_fen: string;
  moves: TacticMove[];
  themes: string[]; // shown after solving
  explanation: string;
  lichess_game_id: string;
  move_number: number; // full-move number of the user's move in the game
  opponent: string;
  played_at: string;
}

/** How often a theme came up in the user's games (R4). */
export interface ThemeStat {
  theme: string | null; // null = "no clear theme"
  missed: number;
  allowed: number;
  found: number;
  miss_rate: number | null; // 0..1, missed / (missed + found)
}
