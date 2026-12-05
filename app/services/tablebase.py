"""Lichess tablebase client with a permanent cache (specs/features/04-endgames, D5).

`GET {TABLEBASE_URL}/standard?fen=...`, no token. One request at a time across
the app, a 60 s back-off after a 429, cached forever in `tablebase_cache`
(a tablebase result never changes). `probe()` never raises: `None` means
"unavailable" and callers fall back to the engine.
"""
import asyncio
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import chess
import httpx
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.db_models import TablebaseCache

logger = logging.getLogger(__name__)

MAX_PIECES = 7
BACKOFF_SECONDS = 60

# One request at a time across the app. Created per event loop (tests run
# several loops; an asyncio.Lock that waited in one can't be used in another).
_lock: asyncio.Lock | None = None
_lock_loop: asyncio.AbstractEventLoop | None = None
_backoff_until: datetime | None = None


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _get_lock() -> asyncio.Lock:
    global _lock, _lock_loop
    loop = asyncio.get_running_loop()
    if _lock is None or _lock_loop is not loop:
        _lock, _lock_loop = asyncio.Lock(), loop
    return _lock


def _reset() -> None:
    """Forget the back-off (tests)."""
    global _backoff_until
    _backoff_until = None


@dataclass(frozen=True)
class TbMove:
    uci: str
    category: str  # for the side to move after this move, as the API gives it


@dataclass(frozen=True)
class TbResult:
    category: str  # for the side to move: win, draw, loss, cursed-win, ...
    moves: list[TbMove]  # in the API's order, best first


def tb_key(board: chess.Board) -> str:
    """The cache key: the FEN without its move counters."""
    return " ".join(board.fen().split()[:4])


def _parse(body) -> TbResult:
    """Raises ValueError on a body that isn't a tablebase answer."""
    try:
        category = body["category"]
        moves = [TbMove(str(m["uci"]), str(m["category"])) for m in body.get("moves", [])]
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("not a tablebase answer") from exc
    if not isinstance(category, str):
        raise ValueError("not a tablebase answer")
    return TbResult(category, moves)


async def _save(bind, row: TablebaseCache) -> None:
    """Write one cache row in its own short session, so a failed write can't
    roll back (and expire) the caller's session."""
    async with AsyncSession(bind, expire_on_commit=False) as writer:
        await writer.merge(row)
        await writer.commit()


async def _cached(db: AsyncSession, key: str, refresh: bool = False) -> TbResult | None:
    row = await db.get(TablebaseCache, key, populate_existing=refresh)
    if row is None:
        return None
    try:
        return _parse(json.loads(row.body))
    except ValueError:
        return None


class Tablebase:
    """The shared client (`app.state.tablebase`); its httpx client carries the
    Blundr User-Agent and a few seconds' timeout, and is owned by the caller."""

    def __init__(self, client: httpx.AsyncClient, base_url: str):
        self.client = client
        self.base_url = base_url.rstrip("/")

    async def probe(self, db: AsyncSession, board: chess.Board) -> TbResult | None:
        """The tablebase's verdict on `board`, or None when it can't be had
        (too many pieces, castling rights, backing off, an error)."""
        try:
            return await self._probe(db, board)
        except Exception:  # never fail detection over the tablebase
            logger.exception("Tablebase probe failed")
            return None

    async def _probe(self, db: AsyncSession, board: chess.Board) -> TbResult | None:
        global _backoff_until
        if len(board.piece_map()) > MAX_PIECES or board.castling_rights:
            return None
        key = tb_key(board)
        hit = await _cached(db, key)
        if hit is not None:
            return hit
        async with _get_lock():
            # Another probe may have fetched it while this one waited its turn
            hit = await _cached(db, key, refresh=True)
            if hit is not None:
                return hit
            if _backoff_until is not None and _backoff_until > _now():
                return None
            try:
                resp = await self.client.get(f"{self.base_url}/standard", params={"fen": board.fen()})
            except httpx.HTTPError as exc:
                logger.warning("Tablebase request failed: %s", type(exc).__name__)
                return None
            if resp.status_code == 429:
                _backoff_until = _now() + timedelta(seconds=BACKOFF_SECONDS)
                logger.warning("Tablebase rate limit; backing off %d s", BACKOFF_SECONDS)
                return None
            if resp.status_code != 200:
                logger.warning("Tablebase answered %s", resp.status_code)
                return None
            try:
                body = resp.json()
                result = _parse(body)
            except ValueError:
                logger.warning("Tablebase sent an unreadable answer")
                return None
            try:
                await _save(db.bind, TablebaseCache(fen=key, body=json.dumps(body), fetched_at=_now()))
            except SQLAlchemyError as exc:
                # Keep the answer even if it couldn't be cached
                logger.warning("Couldn't cache a tablebase answer: %s", type(exc).__name__)
            return result
