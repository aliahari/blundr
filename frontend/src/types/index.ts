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
  onboarded: boolean; // false: / sends them to /welcome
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
  goal_tactics: number; // daily rings: tactic lines a day
  goal_openings: number; // opening variations a day
  goal_endgames: number; // endgame runs a day
  timezone: string; // IANA zone; "today" starts at its midnight
}

export type SettingsUpdate = Partial<Omit<SettingsInfo, 'username' | 'lichess_username'>>;

// --- Daily rings (specs/features/app-structure/daily-rings.md) ---

export type RingArea = 'openings' | 'tactics' | 'endgames';

export interface Ring {
  area: RingArea;
  done: number; // items finished since the user's local midnight
  goal: number;
}

/** What is left to train today in one area, in ring units (GET /training/plan). */
export interface PlanArea extends Ring {
  due: number;
  todo: number; // min(what's left of the goal, due)
}

// --- Stats ---

export interface StatsOverview {
  games_analyzed: number;
  tactics_missed: number;
  tactics_allowed: number;
  tactics_mastered: number; // tactics whose cards all have 3+ right answers in a row
  due_now: number;
  reviews_done: number;
}

export interface TimelinePoint {
  date: string;
  games: number;
  tactics: number; // plies where you missed or allowed a tactic, in games played that day
  reviews: number;
  mastered_pct: number | null;
}

export type RatePhase = 'all' | 'opening' | 'middlegame' | 'endgame';

/** One week of tactical mistakes (missed or allowed) per 100 of the user's moves. */
export interface TacticRatePoint {
  week: string; // Monday the week starts on, YYYY-MM-DD
  games: number; // games with move data that week
  user_moves: number;
  tactics: number;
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
  error: string | null;
  last_synced_at?: string | null;
  // The sync's background task (analysis, then the move backfill) still runs
  sync_running?: boolean;
  // Tactics found in games not yet checked: its own job after a sync (03-tactics)
  tactics_total?: number;
  tactics_done?: number;
  tactics_running?: boolean;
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
  also_good: string[]; // your move: sound alternatives, not wrong (UCI)
}

/** A whole line, from the start to the end of one branch of your repertoire. */
export interface LinePractice {
  color: Color;
  title: string | null;
  moves: LineMove[];
  out_of_theory_at: number | null; // index of the first move that isn't theory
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

export interface ReviewStats {
  due_now: number;
  new_remaining_today: number;
  total_cards: number;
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
  complete: boolean; // `total` is the whole course (else it can still grow: "so far")
  drill: Drill | null; // a resumed course opens in its drill
  due: number; // variations with a move due for review
  entry_fen: string; // the position at the course's entry point
}

// --- Course variations (specs/features/02-openings/course-variations.md) ---

export interface VariationExit {
  played_at: string;
  lichess_url: string;
  ply: number; // 1-based ply of the move the user left on
  played_san: string;
  expected_san: string;
  before_learned: boolean; // the game was played before that course move was learned
}

export interface VariationRow {
  moves: string[]; // SAN from the start
  branch_ply: number; // the plies before this are shared with other variations
  opening: OpeningLabel | null;
  due: boolean;
  met: number;
  completed: number;
  exits: number;
  last_exit: VariationExit | null;
}

export interface CourseVariations {
  games: number;
  early_exits: number;
  last_early_exit: VariationExit | null;
  to_learn: number;
  variations: VariationRow[];
}

/** A course page's counts (specs/features/app-structure/course-openings.md). */
export interface CourseSummary {
  due_variations: number;
  new_variations: number;
  learned_moves: number;
  mastered_moves: number;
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
  complete: boolean; // `total` is the whole course (else "so far")
  drill: Drill | null; // while a variation is being replayed
  opening: OpeningLabel | null; // the deepest named opening reached by `fen`
  also_good: string[]; // "yours": sound alternatives, not wrong (UCI)
  out_of_theory_at: number | null; // over the moves played so far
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
  played_san: string; // the user's move in the game
  played_uci: string;
  lichess_game_id: string;
  move_number: number; // full-move number of the user's move in the game
  opponent: string;
  played_at: string; // naive UTC
  history?: TacticHistory | null; // review queue only; null in Woodpecker
  ai_explanation?: TacticAiExplanation | null; // Claude's, shown after solving; null until written
  teach?: TacticTeach | null; // review queue: a never-answered tactic is taught first
}

/** The teaching card of a never-answered tactic (teach-first.md, T1). */
export interface TacticTeach {
  outcome: 'missed' | 'allowed';
  fen: string; // before the user's game move, user to move
  played_uci: string;
  played_san: string;
  better_uci: string;
  better_san: string;
  line: { uci: string; san: string }[]; // to step through from `fen`
}

/** Claude's explanation of a tactic, in two parts (tactics-polish.md, E). */
export interface TacticAiExplanation {
  best_move: string; // why the puzzle's solution works
  your_move: string; // what was wrong with the move played in the game
}

/** The tactic's review history before this review (progress-stats D4). */
export interface TacticHistory {
  times: number; // distinct days with at least one answer
  answers: number;
  right: number;
  last_wrong_at: string | null; // naive UTC ISO
  days: TacticHistoryDay[]; // one per local day with answers, oldest first, the last 20
}

export interface TacticHistoryDay {
  date: string; // YYYY-MM-DD, the user's timezone
  right: number;
  wrong: number;
}

// --- Woodpecker drills (specs/features/03-tactics/woodpecker.md) ---

export interface WoodpeckerSources {
  months: { month: string; count: number }[]; // "2026-11", newest first
  recent: number;
}

export type WoodpeckerSize = 25 | 50 | 100;

export interface SlowPosition {
  item_id: number;
  seconds: number;
  san: string; // the first move to find
  themes: string[];
}

export interface WoodpeckerCycle {
  cycle: number;
  positions: number;
  correct: number;
  accuracy: number; // 0..1, right first time
  total_seconds: number;
  avg_seconds: number;
  slowest: SlowPosition[];
}

export interface WoodpeckerSet {
  id: number;
  name: string;
  source: 'month' | 'recent';
  source_month: string | null;
  size: number;
  positions: number;
  status: 'active' | 'done' | 'stopped';
  cycle: number;
  done_in_cycle: number;
  cycle_seconds: number; // solving time so far this cycle
  cycle_complete: boolean;
  last_cycle: WoodpeckerCycle | null;
  target_seconds: number | null; // half the previous cycle's time
  created_at: string;
  finished_at: string | null;
}

export interface WoodpeckerSetDetail extends WoodpeckerSet {
  cycles: WoodpeckerCycle[]; // complete cycles, oldest first
}

export interface WoodpeckerPosition {
  item_id: number;
  set_id: number;
  cycle: number;
  index: number;
  positions: number;
  practice: TacticPractice;
}

export interface WoodpeckerAttemptOut {
  cycle_end: WoodpeckerCycle | null;
  set: WoodpeckerSet;
}

/** How often a theme came up in the user's games (R4). */
export interface ThemeStat {
  theme: string | null; // null = "no clear theme"
  missed: number;
  allowed: number;
  found: number;
  miss_rate: number | null; // 0..1, missed / (missed + found)
}

/** One theme in one calendar month (progress-stats D2). */
export interface ThemeMonth {
  month: string; // "2026-11"
  missed: number;
  allowed: number;
  found: number;
  miss_rate: number | null; // null under 2 moments (missed + found)
}

export interface ThemeTrend extends ThemeStat {
  by_month: ThemeMonth[]; // one per TacticThemes.months, in order
}

/** GET /stats/tactic-themes */
export interface TacticThemes {
  months: string[]; // oldest first
  themes: ThemeTrend[];
}

/** GET /stats/endgames: one calendar month (user's timezone), oldest first */
export interface EndgameMonth {
  month: string; // "2026-11"
  win_games: number; // endgames reached expected to win
  won: number;
  win_rate: number | null; // percent, one decimal; null under 2 games
  draw_games: number; // endgames reached expected to draw
  held: number; // drawn or won
  held_rate: number | null;
  clock_losses: number; // ended worse on the clock: in neither rate
}

/** GET /endgames: one missed endgame, newest first */
export interface EndgameItem {
  id: number;
  played_at: string;
  ending_type: string;
  ending_label: string;
  target: 'win' | 'draw';
  actual: 'draw' | 'loss';
  explained: boolean;
  /** A themed tactic drills the same move: no endgame card (R6.1). */
  in_tactics: boolean;
}

/** GET /reviews/endgame: the most urgent due endgame card, to play out (04-endgames D10).
 * No ending type or explanation: those come from the reveal after the graded run. */
export interface EndgamePractice {
  card_id: number;
  endgame_id: number;
  fen_start: string; // the player to move
  target: 'win' | 'draw'; // win: "convert" card, draw: "hold"
  player_color: 'white' | 'black';
  played_at: string;
  opponent: string;
  due_count: number;
}

/** Where a failed run slipped: `ply` is the 1-based index of the slipping move in the run.
 *  Null when no move is to blame: the move was the engine's best (the position was already
 *  worse), or a convert run ran out of moves still not clearly winning. */
export interface EndgameSlip {
  ply: number;
  played_uci: string;
  better_uci: string | null;
}

/** POST /endgames/{id}/move (D9). */
export interface EndgameMoveResult {
  status: 'playing' | 'secured' | 'failed';
  reply_uci: string | null;
  slipped: EndgameSlip | null;
}

/** GET /endgames/{id}/reveal: shown after the graded run. */
export interface EndgameReveal {
  ending_type: string;
  ending_label: string;
  explanation: { what_went_wrong: string; the_idea: string } | null;
  played_san: string;
  best_san: string;
  line_san: string[];
}
