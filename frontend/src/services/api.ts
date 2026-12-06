import {
  GameRequest,
  GameListResponse,
  GameType,
  UserInfo,
  AnalysisStatus,
  RepertoireDepthPoint,
  Color,
  CourseConflict,
  CourseOut,
  CourseVariations,
  CourseStep,
  CourseSummary,
  NamedLine,
  SuggestedFamily,
  DeviationInfo,
  EndgameItem,
  EndgameMonth,
  EndgameMoveResult,
  EndgamePractice,
  EndgameReveal,
  PositionPanel,
  RepertoireGraph,
  ExplanationInfo,
  RatePhase,
  PlanArea, Ring,
  RingArea,
  LinePractice,
  RepertoireSummary,
  ReviewCardInfo,
  ReviewStats,
  SettingsInfo,
  SettingsUpdate,
  StatsOverview,
  TacticPractice,
  TacticThemes,
  TacticRatePoint,
  TimelinePoint,
  WoodpeckerAttemptOut,
  WoodpeckerPosition,
  WoodpeckerSet,
  WoodpeckerSetDetail,
  WoodpeckerSize,
  WoodpeckerSources,
} from '../types';

const API_BASE_URL = '/api';
const TOKEN_KEY = 'blundr_token';

// --- Token management ---

export const getToken = (): string | null => localStorage.getItem(TOKEN_KEY);
export const setToken = (token: string): void => localStorage.setItem(TOKEN_KEY, token);
export const clearToken = (): void => localStorage.removeItem(TOKEN_KEY);

/**
 * Structured API error. The backend's global exception handlers (see
 * app/main.py) return a machine-readable `error` discriminant alongside
 * `detail` (e.g. "user_not_found", "rate_limit_exceeded"), so callers can
 * branch on `code` for tailored messaging instead of pattern-matching a
 * freeform string.
 */
export class ApiError extends Error {
  code: string;
  status: number;
  retryAfter?: number;
  /** The raw `detail` from the response (e.g. the conflict list of a 409). */
  detail?: unknown;

  constructor(message: string, code: string, status: number, retryAfter?: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.retryAfter = retryAfter;
    this.detail = detail;
  }
}

/**
 * Calculate date range based on period
 */
export const getDateRange = (period: string): { start: string; end: string } => {
  const today = new Date();
  const end = new Date(today);
  const start = new Date(today);

  switch (period) {
    case '1month':
      start.setMonth(start.getMonth() - 1);
      break;
    case '3months':
      start.setMonth(start.getMonth() - 3);
      break;
    case '1year':
      start.setFullYear(start.getFullYear() - 1);
      break;
    case 'alltime':
    default:
      // Set to a reasonable start date (Lichess was founded in 2010)
      start.setFullYear(2010, 0, 1);
      break;
  }

  return {
    start: formatDate(start),
    end: formatDate(end),
  };
};

/**
 * Format date as YYYY-MM-DD
 */
const formatDate = (date: Date): string => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

/**
 * Map frontend game type to backend game type
 */
const mapGameType = (gameType: string): GameType => {
  const mapping: Record<string, GameType> = {
    'bullet': 'bullet',
    'blitz': 'blitz',
    'rapid': 'rapid',
  };
  return mapping[gameType] || 'all';
};

/**
 * Fetch games from the backend API
 */
export const fetchGames = async (
  username: string,
  period: string,
  gameType: string,
  maxGames: number = 50
): Promise<GameListResponse> => {
  const { start, end } = getDateRange(period);
  const backendGameType = mapGameType(gameType);

  const request: GameRequest = {
    username,
    start_date: start,
    end_date: end,
    max_games: maxGames,
    game_type: backendGameType,
  };

  const response = await fetch(`${API_BASE_URL}/games/fetch`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(request),
  });

  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(
      body.detail || 'Failed to fetch games',
      body.error || 'unknown_error',
      response.status,
      body.retry_after
    );
  }

  return response.json();
};

/**
 * Fetch wrapper that attaches the JWT and normalizes errors to ApiError.
 */
const authFetch = async <T>(path: string, options: RequestInit = {}): Promise<T> => {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options.headers as Record<string, string> | undefined),
  };
  const token = getToken();
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const response = await fetch(`${API_BASE_URL}${path}`, { ...options, headers });

  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(
      describeErrorDetail(body.detail),
      body.error || 'unknown_error',
      response.status,
      body.retry_after,
      body.detail
    );
  }

  if (response.status === 204) return undefined as T;
  return response.json();
};

/**
 * FastAPI puts a string in `detail` for HTTPExceptions, but an ARRAY of
 * {loc, msg} objects for request-validation errors — flatten the latter
 * into something a human can act on ("password: String should have at
 * least 8 characters").
 */
const describeErrorDetail = (detail: unknown): string => {
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((e: any) => {
        const field = Array.isArray(e?.loc) ? e.loc[e.loc.length - 1] : null;
        return e?.msg ? (field ? `${field}: ${e.msg}` : e.msg) : null;
      })
      .filter(Boolean);
    if (parts.length > 0) return parts.join('; ');
  }
  return 'Request failed';
};

// --- Auth API ---

/** Where the "Sign in with Lichess" button points: the server runs the sign-in. */
export const LICHESS_SIGN_IN_URL = `${API_BASE_URL}/auth/lichess/start`;

export const getMe = async (): Promise<UserInfo> => authFetch<UserInfo>('/auth/me');

/** Onboarding finished or skipped: /welcome is never shown again. */
export const finishOnboarding = async (): Promise<void> =>
  authFetch<void>('/onboarding/done', { method: 'POST' });

// --- Analysis API ---

export const startAnalysis = async (
  lichessUsername: string,
  period: string,
  gameType: string,
  maxGames: number = 20
): Promise<AnalysisStatus> => {
  const { start, end } = getDateRange(period);
  return authFetch<AnalysisStatus>('/analysis/start', {
    method: 'POST',
    body: JSON.stringify({
      lichess_username: lichessUsername,
      start_date: start,
      end_date: end,
      max_games: maxGames,
      game_type: mapGameType(gameType),
    }),
  });
};

export const getAnalysisStatus = async (): Promise<AnalysisStatus> =>
  authFetch<AnalysisStatus>('/analysis/status');

/**
 * Sync games + analysis from the user's saved preferences.
 * Non-forced syncs are skipped server-side within 24h of the last one;
 * force=true (the Sync now button) always runs.
 */
export const startSync = async (force: boolean = false): Promise<AnalysisStatus> =>
  authFetch<AnalysisStatus>(`/analysis/sync${force ? '?force=true' : ''}`, { method: 'POST' });

// --- Settings API ---

export const getSettings = async (): Promise<SettingsInfo> =>
  authFetch<SettingsInfo>('/settings');

export const updateSettings = async (update: SettingsUpdate): Promise<SettingsInfo> =>
  authFetch<SettingsInfo>('/settings', {
    method: 'PUT',
    body: JSON.stringify(update),
  });

// --- Daily rings (specs/features/app-structure/daily-rings.md) ---

/** Today's rings: items finished since the user's local midnight, per area. */
export const getToday = async (): Promise<Ring[]> => authFetch<Ring[]>('/training/today');

const newRunId = (): string =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2)}`;

/**
 * Record a training item played to its end (a tactic line, an opening
 * variation). Fire-and-forget: a ring that misses one run is better than a
 * board that shows an error, so failures are only logged. One retry with the
 * same run id, which the server counts once.
 */
let postingRun: Promise<unknown> = Promise.resolve();

export const postTrainingRun = (area: RingArea, ref: string | number): void => {
  const body = JSON.stringify({ area, ref: String(ref), run_id: newRunId() });
  const send = () => authFetch<void>('/training/runs', { method: 'POST', body });
  postingRun = send().catch(() => send().catch(err => console.warn('Training run not recorded', err)));
};

/** Today's counts per area. Waits for a run still being posted, so it is counted. */
export const getTrainingPlan = async (): Promise<PlanArea[]> => {
  await postingRun;
  return authFetch<PlanArea[]>('/training/plan');
};

// --- Stats API ---

export const getStatsOverview = async (): Promise<StatsOverview> =>
  authFetch<StatsOverview>('/stats/overview');

export const getTimeline = async (days: number = 30): Promise<TimelinePoint[]> =>
  authFetch<TimelinePoint[]>(`/stats/timeline?days=${days}`);

/** Tactical mistakes (missed or allowed) per 100 of your moves, per week. */
export const getTacticRate = async (
  weeks: number = 12,
  phase: RatePhase = 'all',
): Promise<TacticRatePoint[]> =>
  authFetch<TacticRatePoint[]>(`/stats/tactic-rate?weeks=${weeks}&phase=${phase}`);

export const getRepertoireDepth = async (weeks: number = 12): Promise<RepertoireDepthPoint[]> =>
  authFetch<RepertoireDepthPoint[]>(`/stats/repertoire-depth?weeks=${weeks}`);

// --- Reviews API ---

/**
 * Due cards. `kinds` keeps a queue to some kinds of card, each with its own
 * daily limit of new ones; `extraNew` lets that many more new items in past
 * it ("Review more").
 */
export const getDueCards = async (
  limit: number = 20, opts: { kinds?: string[]; extraNew?: number } = {},
): Promise<ReviewCardInfo[]> => {
  const params = new URLSearchParams({ limit: String(limit) });
  for (const k of opts.kinds ?? []) params.append('kind', k);
  if (opts.extraNew) params.set('extra_new', String(opts.extraNew));
  return authFetch<ReviewCardInfo[]>(`/reviews/due?${params}`);
};

/** How many more new items "Review more" lets in. */
export const REVIEW_MORE_STEP = 10;

/** The next whole line to practise, or null when no opening move is due; with
 * `courseId`, only that course's variations. */
export const getLine = async (extraNew: number = 0, courseId?: number): Promise<LinePractice | null> => {
  const params = new URLSearchParams();
  if (extraNew) params.set('extra_new', String(extraNew));
  if (courseId !== undefined) params.set('course_id', String(courseId));
  const query = params.toString();
  return authFetch<LinePractice | null>(`/reviews/line${query ? `?${query}` : ''}`);
};

/** The next tactic to practise, or null when none is due (specs/features/03-tactics, D7). */
// `after`: the tactic just finished, so the next isn't from the same game moment
export const getTacticPractice = async (
  extraNew: number = 0, after?: number,
): Promise<TacticPractice | null> => {
  const params = new URLSearchParams();
  if (extraNew) params.set('extra_new', String(extraNew));
  if (after !== undefined) params.set('after', String(after));
  const query = params.toString();
  return authFetch<TacticPractice | null>(`/reviews/tactic${query ? `?${query}` : ''}`);
};

/** The user read a tactic's teaching card: its cards are introduced, first quiz tomorrow. */
export const markTaught = async (tacticId: number): Promise<{ due_at: string }> =>
  authFetch<{ due_at: string }>(`/reviews/tactic/${tacticId}/taught`, { method: 'POST' });

// --- Woodpecker drills (specs/features/03-tactics/woodpecker.md) ---

export const getWoodpeckerSources = async (): Promise<WoodpeckerSources> =>
  authFetch<WoodpeckerSources>('/woodpecker/sources');

export const getWoodpeckerSets = async (): Promise<WoodpeckerSet[]> =>
  authFetch<WoodpeckerSet[]>('/woodpecker/sets');

export const createWoodpeckerSet = async (
  source: 'month' | 'recent', month: string | null, size: WoodpeckerSize,
): Promise<WoodpeckerSet> =>
  authFetch<WoodpeckerSet>('/woodpecker/sets', {
    method: 'POST', body: JSON.stringify({ source, month, size }),
  });

export const getWoodpeckerSet = async (id: number): Promise<WoodpeckerSetDetail> =>
  authFetch<WoodpeckerSetDetail>(`/woodpecker/sets/${id}`);

/** The cycle's next position; null when the cycle is complete or the set isn't active. */
export const getWoodpeckerNext = async (id: number): Promise<WoodpeckerPosition | null> =>
  authFetch<WoodpeckerPosition | null>(`/woodpecker/sets/${id}/next`);

export const postWoodpeckerAttempt = async (
  id: number, attempt: { item_id: number; cycle: number; correct: boolean; seconds: number },
): Promise<WoodpeckerAttemptOut> =>
  authFetch<WoodpeckerAttemptOut>(`/woodpecker/sets/${id}/attempts`, {
    method: 'POST', body: JSON.stringify(attempt),
  });

export const startWoodpeckerCycle = async (id: number): Promise<WoodpeckerSet> =>
  authFetch<WoodpeckerSet>(`/woodpecker/sets/${id}/next-cycle`, { method: 'POST' });

export const stopWoodpeckerSet = async (id: number): Promise<WoodpeckerSet> =>
  authFetch<WoodpeckerSet>(`/woodpecker/sets/${id}/stop`, { method: 'POST' });

/** The user's weak themes: themes that came up 3+ times, most missed + allowed first. */
/** Every theme's totals and monthly miss rate (progress-stats D3). */
export const getTacticThemes = async (months: number = 12): Promise<TacticThemes> =>
  authFetch<TacticThemes>(`/stats/tactic-themes?months=${months}`);

/** Endgame conversion per month, last 12 months, oldest first (specs/features/04-endgames D8). */
export const getEndgameStats = async (): Promise<EndgameMonth[]> =>
  authFetch<EndgameMonth[]>('/stats/endgames');

/** The user's missed endgames, newest first. */
export const getEndgames = async (): Promise<EndgameItem[]> =>
  authFetch<EndgameItem[]>('/endgames');

/** The most urgent due endgame card, or null when none is due (04-endgames D10). */
export const getEndgamePractice = async (): Promise<EndgamePractice | null> =>
  authFetch<EndgamePractice | null>('/reviews/endgame');

/** Judges a run's last move: `moves` is every move since fen_start, the player's last
 * included (D9). A 503 means the engine is busy; the same moves can be sent again. */
export const postEndgameMove = async (endgameId: number, moves: string[]): Promise<EndgameMoveResult> =>
  authFetch<EndgameMoveResult>(`/endgames/${endgameId}/move`, {
    method: 'POST',
    body: JSON.stringify({ moves }),
  });

/** Ending type, explanation and the better line, after the graded run. */
export const getEndgameReveal = async (endgameId: number): Promise<EndgameReveal> =>
  authFetch<EndgameReveal>(`/endgames/${endgameId}/reveal`);

/** A right or wrong answer; a wrong one starts the card over. */
export const answerCard = async (cardId: number, correct: boolean): Promise<ReviewCardInfo> =>
  authFetch<ReviewCardInfo>(`/reviews/${cardId}`, {
    method: 'POST',
    body: JSON.stringify({ correct }),
  });

/** Review queue counts; with `kinds`, only those kinds and their own daily limit. */
export const getReviewStats = async (kinds: string[] = []): Promise<ReviewStats> => {
  const params = new URLSearchParams();
  for (const k of kinds) params.append('kind', k);
  return authFetch<ReviewStats>(`/reviews/stats${kinds.length ? `?${params}` : ''}`);
};

/**
 * Health check
 */
export const healthCheck = async (): Promise<boolean> => {
  try {
    const response = await fetch(`${API_BASE_URL}/health`);
    return response.ok;
  } catch {
    return false;
  }
};

// --- Repertoire (Phase 2) ---

export const getRepertoireGraph = async (
  color: Color, unfold: string[] = [],
): Promise<RepertoireGraph> => {
  const query = unfold.map((key) => `unfold=${encodeURIComponent(key)}`).join('&');
  return authFetch<RepertoireGraph>(`/repertoire/${color}/graph${query ? `?${query}` : ''}`);
};

/** Everything the panel shows for the position after `line` (uci moves from the start). */
export const getRepertoirePosition = async (color: Color, line: string[]): Promise<PositionPanel> =>
  authFetch<PositionPanel>(`/repertoire/${color}/position?line=${encodeURIComponent(line.join(','))}`);

/** A colour's page: % complete, saved positions, % mastered, cards due. */
export const getRepertoireSummary = async (color: Color): Promise<RepertoireSummary> =>
  authFetch<RepertoireSummary>(`/repertoire/${color}/summary`);

export const getDeviations = async (): Promise<DeviationInfo[]> =>
  authFetch<DeviationInfo[]>('/repertoire/deviations');

/** The explanation for a move, or null when there is none yet. */
export const getExplanation = async (
  positionKey: string, moveUci: string,
): Promise<ExplanationInfo | null> => {
  try {
    return await authFetch<ExplanationInfo>(
      `/openings/explanations?position_key=${encodeURIComponent(positionKey)}&move_uci=${moveUci}`,
    );
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
};

export const writeExplanation = async (body: {
  position_key: string; move_uci: string; their_move: string; why_this_move: string; plan: string;
}): Promise<ExplanationInfo> =>
  authFetch<ExplanationInfo>('/openings/explanations', { method: 'PUT', body: JSON.stringify(body) });

export const reportExplanation = async (id: number, note: string): Promise<{ report_count: number }> =>
  authFetch<{ report_count: number }>(`/openings/explanations/${id}/report`, {
    method: 'POST',
    body: JSON.stringify({ note: note || null }),
  });

// --- Opening courses ---

export const searchOpenings = async (q: string): Promise<NamedLine[]> =>
  authFetch<NamedLine[]>(`/courses/search?q=${encodeURIComponent(q)}`);

export const getSuggestedOpenings = async (color: Color): Promise<SuggestedFamily[]> =>
  authFetch<SuggestedFamily[]>(`/courses/suggested?color=${color}`);

export const getCourses = async (color: Color): Promise<CourseOut[]> =>
  authFetch<CourseOut[]>(`/courses?color=${color}`);

/** Start a course on a named line. A 409 (ApiError.detail = {conflicts}) means it clashes with your repertoire. */
export const startCourse = async (color: Color, spineUci: string[], replace: boolean = false): Promise<CourseOut> =>
  authFetch<CourseOut>('/courses', {
    method: 'POST',
    body: JSON.stringify({ color, spine_uci: spineUci, replace }),
  });

/** The conflicts of a 409 from startCourse / playCourseMove, or null for any other error. */
export const conflictsOf = (err: unknown): CourseConflict[] | null => {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const detail = err.detail as { conflicts?: CourseConflict[] } | undefined;
  return detail?.conflicts ?? null;
};

export const getCourseStep = async (id: number, line: string[]): Promise<CourseStep> =>
  authFetch<CourseStep>(`/courses/${id}/step?line=${encodeURIComponent(line.join(','))}`);

export const playCourseMove = async (
  id: number, line: string[], moveUci: string, replace: boolean = false,
): Promise<CourseStep> =>
  authFetch<CourseStep>(`/courses/${id}/play`, {
    method: 'POST',
    body: JSON.stringify({ line, move_uci: moveUci, replace }),
  });

/** Report a run of the drilled variation; answers with the step from the start. */
export const reportDrillRun = async (id: number, line: string[], clean: boolean): Promise<CourseStep> =>
  authFetch<CourseStep>(`/courses/${id}/drill`, {
    method: 'POST',
    body: JSON.stringify({ line, clean }),
  });

/** A course page's counts: variations to review, new ones to learn, moves learned and mastered. */
export const getCourseSummary = async (id: number): Promise<CourseSummary> =>
  authFetch<CourseSummary>(`/courses/${id}/summary`);

/** How each learned variation of a course met the user's games, and the last exit. */
export const getCourseVariations = async (id: number): Promise<CourseVariations> =>
  authFetch<CourseVariations>(`/courses/${id}/variations`);

/** Delete a course with the moves it taught and their review history. */
export const deleteCourse = async (id: number): Promise<void> =>
  authFetch<void>(`/courses/${id}`, { method: 'DELETE' });

export const goDeeper = async (id: number): Promise<CourseOut> =>
  authFetch<CourseOut>(`/courses/${id}/deeper`, { method: 'POST' });
