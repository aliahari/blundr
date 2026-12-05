import logging
from logging.handlers import RotatingFileHandler

import pytest

from app.log_file import add_file_handler


@pytest.fixture
def remove_handlers():
    added = []
    yield added
    for handler in added:
        for name in ("", "uvicorn"):
            logging.getLogger(name).removeHandler(handler)
        handler.close()


def test_empty_path_adds_nothing():
    before = list(logging.getLogger().handlers)
    assert add_file_handler("") is None
    assert logging.getLogger().handlers == before


def test_app_and_uvicorn_lines_reach_the_file(tmp_path, remove_handlers):
    path = tmp_path / "logs" / "blundr.log"
    handler = add_file_handler(str(path))
    remove_handlers.append(handler)

    assert isinstance(handler, RotatingFileHandler)
    logging.getLogger("app.db").error("database is locked")
    logging.getLogger("uvicorn.error").error("server error")
    handler.flush()

    text = path.read_text()
    assert "app.db - ERROR - database is locked" in text
    assert "uvicorn.error - ERROR - server error" in text


def test_same_path_twice_adds_one_handler(tmp_path, remove_handlers):
    path = str(tmp_path / "blundr.log")
    first = add_file_handler(path)
    remove_handlers.append(first)
    assert add_file_handler(path) is first
    assert logging.getLogger().handlers.count(first) == 1
