"""
Test configuration.

Points the app at a throwaway SQLite file BEFORE any app module is imported
(pydantic-settings reads the environment when app.config instantiates), so
tests never touch the real blundr.db.
"""
import os
import pathlib

_TEST_DB = pathlib.Path(__file__).parent / "test_blundr.db"
if _TEST_DB.exists():
    _TEST_DB.unlink()

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_TEST_DB}"
# FSRS without fuzzing, so intervals are exact (specs/features/fsrs/fsrs.md)
os.environ.setdefault("SRS_FUZZ", "false")
os.environ["JWT_SECRET"] = "test-secret"
# A fixed test key for encrypting Lichess tokens, and the TestClient's host
os.environ["LICHESS_TOKEN_KEY"] = "zQ6KZ1_Dj0v_nXG3q6xYrlrPvrAm2cJulHp8qsF4Hlg="
os.environ["PUBLIC_URL"] = "http://testserver"
os.environ["LICHESS_OAUTH_CLIENT_ID"] = "blundr.ch"
os.environ["OWNER_LICHESS_USERNAME"] = ""
# Never download 40H or build the masters file during tests
os.environ["MASTERS_AUTO_BUILD"] = "false"
# No background explorer/engine work from the repertoire builder
os.environ["BUILDER_PREFETCH"] = "false"
# Never call the live Lichess tablebase: an address nothing listens on (probe() returns None)
os.environ["TABLEBASE_URL"] = "http://127.0.0.1:9"
os.environ["MASTERS_DB_PATH"] = str(pathlib.Path(__file__).parent / "test_masters.sqlite")

# ONE shared TestClient for every test module. Each TestClient runs its own
# event loop, but the app's shared httpx pool (app.state.lichess_client)
# binds its locks to whichever loop first uses it — two module-level
# TestClients therefore poison each other the moment both touch Lichess.
# The env setup above must happen before this import.
from contextlib import ExitStack  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

_client_stack = ExitStack()
client = _client_stack.enter_context(TestClient(app))
