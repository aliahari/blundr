"""
Application configuration using Pydantic Settings.
"""

from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode


def _split_csv(value):
    """
    Accept a comma-separated string for List[str] settings fields.

    pydantic-settings auto-decodes list-typed env values as JSON *before*
    any validator runs — NoDecode (below) turns that off for these two
    fields so this "before" validator actually receives the raw string.
    Every place this project documents these fields (.env.example, README,
    docker-compose.yml) uses plain comma-separated values — much more
    natural to hand-write than a quoted JSON array in a shell/.env context.
    """
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return value


CsvList = Annotated[list[str], NoDecode]


def _split_floats(value):
    """Comma-separated floats (empty string -> [])."""
    if isinstance(value, str):
        return [float(v) for v in value.split(",") if v.strip()]
    return value


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    APP_NAME: str = "Chess Blunder Analyzer"
    APP_VERSION: str = "0.1.0"
    DEBUG: bool = True
    # Also write logs to this file, rotated at 10 MB (5 kept); "" = stderr only.
    # Production puts it in the data volume so logs survive a deploy.
    LOG_FILE: str = ""

    # CORS settings. "*" is rejected by browsers/CORSMiddleware once
    # allow_credentials=True is set (which this app does), so default to an
    # explicit origin list matching the frontend dev server instead.
    CORS_ORIGINS: CsvList = ["http://localhost:3000", "http://127.0.0.1:3000"]

    # Lichess API settings
    LICHESS_API_BASE_URL: str = "https://lichess.org/api"
    LICHESS_API_TIMEOUT: float = 30.0
    LICHESS_RATE_LIMIT_DELAY: float = 1.0  # Seconds between requests
    # Optional Personal Access Token (https://lichess.org/account/oauth/token/create,
    # no scopes needed — game data is public). Lichess throttles the games
    # export stream by who's asking: 20 games/s anonymous, 30/s OAuth
    # authenticated, 60/s authenticated fetching your own games. Leave empty
    # to call anonymously.
    LICHESS_TOKEN: str = ""

    # Sign in with Lichess (specs/features/lichess-sign-in/design.md).
    # PUBLIC_URL builds the OAuth redirect URI; LICHESS_TOKEN_KEY is the Fernet
    # key users' Lichess tokens are encrypted with (only in the server's .env);
    # signing in is off while it's empty. OWNER_LICHESS_USERNAME gets is_owner.
    PUBLIC_URL: str = "http://localhost:3000"
    LICHESS_OAUTH_CLIENT_ID: str = "blundr.ch"
    LICHESS_TOKEN_KEY: str = ""
    OWNER_LICHESS_USERNAME: str = ""

    # The repertoire builder prepares the next steps in the background
    # (explorer data, engine lines); off in tests
    BUILDER_PREFETCH: bool = True

    # Default settings for game fetching
    DEFAULT_MAX_GAMES: int = 100
    # How far back a user's first sync looks; later ones use their sync_days_back
    FIRST_SYNC_DAYS: int = 365
    DEFAULT_GAME_TYPES: CsvList = ["rapid", "blitz", "classical"]

    _split_cors = field_validator("CORS_ORIGINS", mode="before")(_split_csv)
    _split_game_types = field_validator("DEFAULT_GAME_TYPES", mode="before")(_split_csv)

    # Review scheduling with FSRS (specs/features/fsrs/fsrs.md)
    SRS_DESIRED_RETENTION: float = 0.9  # target recall probability (specs/features/fsrs/fsrs.md)
    SRS_MAX_INTERVAL_DAYS: int = 365  # longest interval (specs/features/fsrs/fsrs.md)
    SRS_FUZZ: bool = True  # spread same-day due dates; off in tests (specs/features/fsrs/fsrs.md)
    # Tuned FSRS parameters, comma-separated; empty = defaults (specs/features/fsrs/fsrs.md)
    SRS_FSRS_PARAMETERS: Annotated[list[float], NoDecode] = []

    _split_fsrs_parameters = field_validator("SRS_FSRS_PARAMETERS", mode="before")(_split_floats)

    # Database
    DATABASE_URL: str = "sqlite+aiosqlite:///./blundr.db"

    # Auth
    JWT_SECRET: str = "dev-secret-change-me"  # override via .env in any real deployment
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRES_MINUTES: int = 60 * 24 * 7  # 7 days

    # Engine analysis. Depth-limited search is far faster than a fixed time
    # per position (simple positions resolve in milliseconds instead of
    # always burning the full budget). Depth 12 was the shallowest setting
    # that matched a depth-20 ground truth on real games — depth 10 missed
    # an endgame blunder (see scripts/compare_detection.py).
    STOCKFISH_PATH: str = "stockfish"  # resolved via PATH by default
    ANALYSIS_DEPTH: int = 12  # fixed search depth per position
    ANALYSIS_MAX_TIME_PER_POSITION: float = 0.5  # hard cap so no position can stall
    ANALYSIS_CONCURRENCY: int = 4  # parallel engine workers per analysis job
    BLUNDER_WINPROB_THRESHOLD: float = 25.0  # win-% drop that counts as a blunder
    # A big drop from an already-lost position isn't useful to drill — the
    # player's win% right before the move must be at least this for the
    # move to be flagged as a blunder.
    BLUNDER_MIN_WINPROB_BEFORE: float = 40.0
    # Extra plies of the post-blunder line to precompute (beyond the
    # immediate refutation) so the avoid card's first-exposure intro can
    # step through several moves with zero engine calls at review time.
    REFUTATION_LINE_PLIES: int = 4

    # Opening explanations written by Claude (specs/features/02-openings, D4).
    # Unset key: generation is off and positions simply have no explanation
    # until the owner writes one. The model is settled by the benchmark
    # (scripts/benchmark_explanations.py); Opus is the default until then.
    ANTHROPIC_API_KEY: str | None = None
    EXPLANATION_MODEL: str = "claude-opus-5-5"
    EXPLANATION_POLL_SECONDS: int = 300  # how often open batches are checked
    # Direct (full-price) calls a day across the app for the moves just ahead
    # of a user in an opening course; past it they wait for a batch.
    COURSE_EXPLANATIONS_PER_DAY: int = 200
    # How a course picks the user's move off its named line
    # (specs/features/app-structure/course-review-learn.md, C1): engine moves
    # within COURSE_WINDOW_CP of the best (theory: COURSE_THEORY_WINDOW_CP);
    # another allowed move replaces the engine's pick only when it scores
    # COURSE_LEVEL_GAP more at the user's level, with COURSE_LEVEL_MIN_GAMES
    # games on both.
    COURSE_WINDOW_CP: int = 50
    COURSE_THEORY_WINDOW_CP: int = 100
    COURSE_LEVEL_MIN_GAMES: int = 200
    COURSE_LEVEL_GAP: float = 0.05

    # Tactics detection (specs/features/03-tactics, D3)
    TACTICS_DEPTH: int = 18
    TACTICS_MAX_PLIES: int = 12
    TACTICS_GAP_CP: int = 200
    TACTICS_NO_THEME_GAP_CP: int = 300
    TACTICS_LOST_FLOOR_CP: int = -300
    TACTICS_ACCEPT_CP: int = 100

    # Woodpecker drills: a set is done when one cycle is at least this right
    # first time and faster than this on average (specs/features/03-tactics/woodpecker.md)
    WOODPECKER_DONE_SECONDS: float = 10.0
    WOODPECKER_DONE_ACCURACY: float = 0.9

    # Missed endgames (specs/features/04-endgames, D1, D3, D5)
    ENDGAME_WIN_CP: int = 300  # expected win at or above this (user's side)
    ENDGAME_DRAW_CP: int = 100  # expected draw within ± this
    ENDGAME_DEPTH: int = 20  # engine depth for positions in an endgame window
    # Play it out (F2, D9): the engine the player plays against, and how many
    # moves the target must be kept for the run to count as converted / held
    ENDGAME_PLAY_DEPTH: int = 18
    ENDGAME_PLAY_MS: int = 1500  # time cap per engine move
    ENDGAME_SECURE_MOVES: int = 10
    TABLEBASE_URL: str = "https://tablebase.lichess.ovh"

    # Master move statistics built from the 40H database (repertoire graph).
    # Empty = masters.sqlite beside the main database file.
    MASTERS_DB_PATH: str = ""
    # Download 40H and build the file in the background at startup when it's
    # missing or stale (a few minutes, once). Off in tests.
    MASTERS_AUTO_BUILD: bool = True

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        case_sensitive = False
        # .env is shared with docker-compose (DOMAIN, STOCKFISH_* build args
        # — see .env.example) which aren't Settings fields; without this,
        # Settings() crashes on any key it doesn't recognize.
        extra = "ignore"


# Create settings instance
settings = Settings()
