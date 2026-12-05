"""Application logs in a rotating file, so they outlive the container.

Docker drops a container's logs when a deploy recreates it; a file in the
data volume keeps them (e.g. to search for "database is locked").
"""
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG_FORMAT = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
MAX_BYTES = 10 * 1024 * 1024
BACKUP_COUNT = 5

# Root gets the app's own lines; "uvicorn" doesn't propagate to root, so its
# startup and server errors need the handler too. Access lines are left out.
_LOGGERS = ("", "uvicorn")


def add_file_handler(path: str) -> RotatingFileHandler | None:
    """Also write logs to `path` (rotated at 10 MB, 5 kept); "" = off.

    Called again with the same path (a reload, a test), it adds nothing.
    """
    if not path:
        return None
    target = Path(path).resolve()
    for name in _LOGGERS:
        for handler in logging.getLogger(name).handlers:
            if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) == target:
                return handler
    target.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        target, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    for name in _LOGGERS:
        logging.getLogger(name).addHandler(handler)
    return handler
