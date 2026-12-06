"""
FastAPI application entry point for Chess Blunder Analyzer.

This module sets up the FastAPI application with:
- CORS middleware
- Exception handlers
- API routers
- Health check endpoints
"""
import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import settings
from .db import create_tables
from .log_file import LOG_FORMAT, add_file_handler
from .routes import (
    analysis_router,
    auth_router,
    courses_router,
    endgames_router,
    games_router,
    onboarding_router,
    openings_router,
    repertoire_router,
    reviews_router,
    settings_router,
    stats_router,
    training_router,
    woodpecker_router,
)
from .services.explanation_service import explanation_worker, finish_direct_calls
from .services.lichess_client import USER_AGENT, LichessClient
from .services.masters_service import MastersBook, ensure_masters_db, masters_db_path
from .services.opening_book import load_opening_book
from .services.play_engine import PlayEngine
from .services.tablebase import Tablebase
from .services.tactics_backfill import set_tablebase
from .utils.exceptions import (
    GameNotFoundError,
    InvalidDateRangeError,
    LichessAPIError,
    NoGamesFoundError,
    RateLimitExceededError,
    UserNotFoundError,
)

# Configure logging
logging.basicConfig(
    level=logging.DEBUG if settings.DEBUG else logging.INFO,
    format=LOG_FORMAT,
)
add_file_handler(settings.LOG_FILE)
# httpx logs every request at INFO; the app's own lines are what production needs.
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
logger = logging.getLogger(__name__)


# Lifespan manager for startup/shutdown events
async def _build_masters(app: FastAPI, path) -> None:
    if await ensure_masters_db(path):
        app.state.masters_book = MastersBook(path)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan manager."""
    # Startup: one pooled HTTP client and LichessClient shared by every
    # request, instead of a new connection (and a naive per-instance rate
    # limiter) being created and leaked on each request.
    logger.info(f"Starting {settings.APP_NAME} v{settings.APP_VERSION}")
    await create_tables()
    # Opening names and theory moves (Phase 2); a no-op unless the files changed
    await load_opening_book()
    # A distinct User-Agent matters here, not just as good API-citizen
    # practice: Lichess (or infra in front of it) started silently 404-ing
    # requests carrying generic HTTP-library User-Agents (httpx's/curl's
    # defaults) on /api/games/user/{username} instead of a clearer 4xx —
    # confirmed by testing the same request with a custom UA, which reached
    # the real backend (got a genuine 429) instead of the disguised 404.
    lichess_headers = {"User-Agent": USER_AGENT}
    if settings.LICHESS_TOKEN:
        # Raises the Lichess games-export rate limit (20 -> 30 req/s; see
        # config.py). This client only ever talks to lichess.org, so a
        # default Authorization header here can't leak the token elsewhere.
        lichess_headers["Authorization"] = f"Bearer {settings.LICHESS_TOKEN}"
    http_client = httpx.AsyncClient(
        timeout=settings.LICHESS_API_TIMEOUT,
        headers=lichess_headers,
    )
    app.state.lichess_client = LichessClient(client=http_client)
    # Sign in with Lichess: token exchange and account lookups carry the
    # user's own token, so this client has no default Authorization header.
    oauth_http = httpx.AsyncClient(
        timeout=settings.LICHESS_API_TIMEOUT,
        headers={"User-Agent": lichess_headers["User-Agent"]},
    )
    app.state.oauth_http = oauth_http
    # Endgames (Phase 4): the Lichess tablebase, no token, a few seconds' timeout
    tablebase_http = httpx.AsyncClient(timeout=5, headers={"User-Agent": USER_AGENT})
    app.state.tablebase = Tablebase(tablebase_http, settings.TABLEBASE_URL)
    set_tablebase(app.state.tablebase)  # the backfill job's endgame step uses it
    app.state.builder_jobs = {}  # user_id -> the builder's prefetch task
    app.state.analysis_jobs = {}  # user_id -> AnalysisJob (in-memory progress)
    app.state.tactics_jobs = {}  # user_id -> TacticsJob (tactics backfill, Phase 3)
    # The engine endgame runs are played against (Phase 4 F2); its Stockfish
    # process starts on the first search.
    app.state.play_engine = PlayEngine()
    # Opening explanations (Phase 2): a background worker that batches
    # requests to Claude. Returns at once when no ANTHROPIC_API_KEY is set.
    # Accepting positions sets the kick so they're explained soon.
    app.state.explanation_kick = asyncio.Event()
    explanation_task = asyncio.create_task(explanation_worker(app.state.explanation_kick))
    # Master move statistics (repertoire graph). Until the file exists, theory
    # comes from the opening dataset; the build runs in the background and
    # startup never waits on it.
    masters_path = masters_db_path(settings.MASTERS_DB_PATH, settings.DATABASE_URL)
    app.state.masters_book = MastersBook(masters_path)
    masters_task = None
    if settings.MASTERS_AUTO_BUILD:
        masters_task = asyncio.create_task(_build_masters(app, masters_path))
    logger.info("Application is ready")

    yield

    # Shutdown
    explanation_task.cancel()
    if masters_task:
        masters_task.cancel()
    for task in app.state.builder_jobs.values():
        task.cancel()
    # Tactics backfills hold Stockfish processes: cancel them and give their
    # workers a moment to quit their engines.
    tactics_tasks = [j.task for j in app.state.tactics_jobs.values() if j.running]
    for task in tactics_tasks:
        task.cancel()
    if tactics_tasks:
        await asyncio.wait(tactics_tasks, timeout=5)
    await finish_direct_calls()
    await app.state.play_engine.close()
    await http_client.aclose()
    await oauth_http.aclose()
    set_tablebase(None)
    await tablebase_http.aclose()
    logger.info("Shutting down application")


# Create FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    description="Backend service for analyzing chess blunders using spaced repetition. "
                "Fetch games from Lichess, detect blunders, and review them with spaced repetition.",
    version=settings.APP_VERSION,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Retry-After"]
)

# Include API routers
app.include_router(games_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(analysis_router, prefix="/api")
app.include_router(reviews_router, prefix="/api")
app.include_router(settings_router, prefix="/api")
app.include_router(stats_router, prefix="/api")
app.include_router(repertoire_router, prefix="/api")
app.include_router(openings_router, prefix="/api")
app.include_router(courses_router, prefix="/api")
app.include_router(training_router, prefix="/api")
app.include_router(woodpecker_router, prefix="/api")
app.include_router(endgames_router, prefix="/api")
app.include_router(onboarding_router, prefix="/api")


# Global exception handlers
@app.exception_handler(LichessAPIError)
async def lichess_api_error_handler(request: Request, exc: LichessAPIError):
    """Handle Lichess API errors."""
    logger.error(f"Lichess API error: {exc}")
    return JSONResponse(
        status_code=exc.status_code or 502,
        content={
            "error": "lichess_api_error",
            "detail": exc.message,
            "status_code": exc.status_code
        }
    )


@app.exception_handler(UserNotFoundError)
async def user_not_found_error_handler(request: Request, exc: UserNotFoundError):
    """Handle user not found errors."""
    logger.warning(f"User not found: {exc.username}")
    return JSONResponse(
        status_code=404,
        content={
            "error": "user_not_found",
            "detail": exc.message,
            "username": exc.username
        }
    )


@app.exception_handler(GameNotFoundError)
async def game_not_found_error_handler(request: Request, exc: GameNotFoundError):
    """Handle game not found errors."""
    logger.warning(f"Game not found: {exc.game_id}")
    return JSONResponse(
        status_code=404,
        content={
            "error": "game_not_found",
            "detail": exc.message,
            "game_id": exc.game_id
        }
    )


@app.exception_handler(InvalidDateRangeError)
async def invalid_date_range_error_handler(request: Request, exc: InvalidDateRangeError):
    """Handle invalid date range errors."""
    logger.warning(f"Invalid date range: {exc}")
    return JSONResponse(
        status_code=400,
        content={
            "error": "invalid_date_range",
            "detail": exc.message,
            "start_date": str(exc.start_date),
            "end_date": str(exc.end_date)
        }
    )


@app.exception_handler(RateLimitExceededError)
async def rate_limit_exceeded_error_handler(request: Request, exc: RateLimitExceededError):
    """Handle rate limit exceeded errors."""
    logger.warning(f"Rate limit exceeded: {exc}")
    return JSONResponse(
        status_code=429,
        content={
            "error": "rate_limit_exceeded",
            "detail": exc.message,
            "retry_after": exc.retry_after
        },
        headers={"Retry-After": str(exc.retry_after or 60)}
    )


@app.exception_handler(NoGamesFoundError)
async def no_games_found_error_handler(request: Request, exc: NoGamesFoundError):
    """Handle no-games-found as an empty result, not an error."""
    logger.info(f"No games found: {exc}")
    return JSONResponse(
        status_code=200,
        content={
            "games": [],
            "total": 0,
            "username": exc.username,
            "date_range": {"start": str(exc.start_date), "end": str(exc.end_date)}
        }
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Catch-all for anything not covered by a specific handler above."""
    logger.error(f"Unhandled error on {request.url.path}: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content={
            "error": "internal_error",
            "detail": f"An unexpected error occurred: {exc}"
        }
    )


# Health check endpoints
@app.get(
    "/api/health",
    summary="Health check",
    description="Check if the API is running and healthy"
)
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "version": settings.APP_VERSION,
        "app_name": settings.APP_NAME
    }


@app.get(
    "/api/ready",
    summary="Readiness check",
    description="Check if the API is ready to receive requests"
)
async def readiness_check():
    """Readiness check endpoint."""
    return {
        "status": "ready",
        "version": settings.APP_VERSION
    }


@app.get(
    "/",
    summary="Root endpoint",
    description="Root endpoint with API information"
)
async def root():
    """Root endpoint."""
    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/api/docs",
        "health": "/api/health"
    }


# Run the application
def main():
    """Run the application with uvicorn."""
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG,
        log_level="debug" if settings.DEBUG else "info"
    )


if __name__ == "__main__":
    main()
