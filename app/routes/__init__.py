"""
API routes for the Chess Blunder Analyzer.
"""
from .analysis import router as analysis_router
from .auth import router as auth_router
from .courses import router as courses_router
from .endgames import router as endgames_router
from .games import router as games_router
from .onboarding import router as onboarding_router
from .openings import router as openings_router
from .repertoire import router as repertoire_router
from .reviews import router as reviews_router
from .settings import router as settings_router
from .stats import router as stats_router
from .training import router as training_router
from .woodpecker import router as woodpecker_router

__all__ = [
    "games_router",
    "auth_router",
    "analysis_router",
    "reviews_router",
    "settings_router",
    "stats_router",
    "repertoire_router",
    "openings_router",
    "courses_router",
    "training_router",
    "woodpecker_router",
    "endgames_router",
    "onboarding_router",
]
