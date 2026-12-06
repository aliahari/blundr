"""Phase 4 F2, task 3: judging a run move by move and `POST /endgames/{id}/move`
(specs/features/04-endgames/design.md D1, D9; requirements.md R7).

Service tests call `step()` with a fake tablebase (keyed by `tb_key`) and either the real
`PlayEngine` or a stub; no database is needed (only the tablebase reads it). The API tests use
the shared test database and client.
"""

import chess
import pytest

from app.main import app
from app.models.db_models import Endgame
from app.services.endgame_run import step
from app.services.play_engine import EngineBusy, PlayEngine
from app.services.tablebase import TbMove, TbResult, tb_key
from tests.conftest import client
from tests.test_endgame_stats import _game as _api_game
from tests.test_tactics_api import _con, _user


def _eg(fen: str, target: str) -> Endgame:
    return Endgame(fen_start=fen, target=target)


class _FakeTablebase:
    """Categories (side to move) and best-first moves by `tb_key`; None for anything else."""

    def __init__(self, table: dict[str, tuple[str, list[str]]] | None = None):
        self.table = table or {}

    async def probe(self, db, board):
        hit = self.table.get(tb_key(board))
        if hit is None:
            return None
        category, moves = hit
        return TbResult(category, [TbMove(m, "unknown") for m in moves])


class _StubEngine:
    """Answers every search with a fixed cp (side to move) and `best` (default: first legal)."""

    def __init__(self, cp: int, best: str | None = None):
        self.cp, self.best = cp, best
        self.calls = 0

    async def search(self, board):
        self.calls += 1
        if board.is_game_over():
            return None, None
        return self.cp, self.best or next(iter(board.legal_moves)).uci()


class _NoEngine:
    async def search(self, board):
        raise AssertionError("the engine was called")


def _key_after(fen: str, moves: list[str]) -> str:
    board = chess.Board(fen)
    for uci in moves:
        board.push_uci(uci)
    return tb_key(board)


# White K e1 + Q d1 against K e8, White to move: a won ending
KQK = "4k3/8/8/8/8/8/8/3QK3 w - - 0 1"


@pytest.mark.asyncio
async def test_kqk_with_real_engine():
    engine = PlayEngine()
    try:
        eg = _eg(KQK, "win")
        ok = await step(None, eg, ["d1d5"], _FakeTablebase(), engine)
        assert ok.status == "playing" and ok.slipped is None
        board = chess.Board(KQK)
        board.push_uci("d1d5")
        assert chess.Move.from_uci(ok.reply_uci) in board.legal_moves

        # Qd7+?? Kxd7: the queen hangs, a draw
        bad = await step(None, eg, ["d1d7"], _FakeTablebase(), engine)
        assert bad.status == "failed" and bad.reply_uci is None
        assert bad.slipped.ply == 1 and bad.slipped.played_uci == "d1d7"
        assert chess.Move.from_uci(bad.slipped.better_uci) in chess.Board(KQK).legal_moves
        assert bad.slipped.better_uci != "d1d7"
    finally:
        await engine.close()


# White K e1 + R a1 against K e8 + R h8, White (the user) to move, holding the draw
KRKR = "4k2r/8/8/8/8/8/8/R3K3 w - - 0 1"


@pytest.mark.asyncio
async def test_hold_fails_on_tablebase_loss():
    tb = _FakeTablebase({
        _key_after(KRKR, ["e1e2"]): ("draw", ["h8h1"]),
        _key_after(KRKR, ["e1e2", "h8h1"]): ("draw", ["a1h1"]),
        _key_after(KRKR, ["e1e2", "h8h1", "e2d3"]): ("win", ["h1a1"]),  # Black wins
    })
    eg = _eg(KRKR, "draw")
    first = await step(None, eg, ["e1e2"], tb, _NoEngine())
    assert (first.status, first.reply_uci, first.slipped) == ("playing", "h8h1", None)

    second = await step(None, eg, ["e1e2", "h8h1", "e2d3"], tb, _NoEngine())
    assert second.status == "failed"
    assert (second.slipped.ply, second.slipped.played_uci, second.slipped.better_uci) == (
        3, "e2d3", "a1h1")


@pytest.mark.asyncio
async def test_unknown_tablebase_falls_back_to_engine():
    tb = _FakeTablebase({_key_after(KRKR, ["e1e2"]): ("unknown", [])})
    engine = _StubEngine(0, "h8h1")
    out = await step(None, _eg(KRKR, "draw"), ["e1e2"], tb, engine)
    assert (out.status, out.reply_uci) == ("playing", "h8h1")
    assert engine.calls == 1


# More than 7 pieces: the engine alone
MANY = "4k3/pppp4/8/8/8/8/PPPP4/4K3 w - - 0 1"


@pytest.mark.asyncio
async def test_gap_never_fails_mid_run():
    engine = _StubEngine(-200)  # Black to move reads -200: the user is +200, the gap
    out = await step(None, _eg(MANY, "win"), ["a2a3"], _FakeTablebase(), engine)
    assert out.status == "playing" and out.slipped is None
    assert engine.calls == 1  # one search classifies and replies


@pytest.mark.asyncio
async def test_convert_fails_on_definite_draw_hold_does_not():
    out = await step(None, _eg(MANY, "win"), ["a2a3"], _FakeTablebase(), _StubEngine(0))
    assert out.status == "failed" and out.slipped.ply == 1
    held = await step(None, _eg(MANY, "draw"), ["a2a3"], _FakeTablebase(), _StubEngine(0))
    assert held.status == "playing"


# Ten white pawn moves against a shuffling black king (no repetition)
TEN = "4k3/8/8/8/8/8/PPPP4/4K3 w - - 0 1"
_WHITE = ["a2a3", "b2b3", "c2c3", "d2d3", "a3a4", "b3b4", "c3c4", "d3d4", "a4a5", "b4b5"]
_BLACK = ["e8f8", "f8e8"] * 5


def _run(player_moves: int) -> list[str]:
    moves = []
    for i in range(player_moves):
        moves.append(_WHITE[i])
        if i < player_moves - 1:
            moves.append(_BLACK[i])
    return moves


@pytest.mark.asyncio
async def test_ten_moves_secure_or_fail():
    nine = await step(None, _eg(TEN, "win"), _run(9), _FakeTablebase(), _StubEngine(-500))
    assert nine.status == "playing"

    won = await step(None, _eg(TEN, "win"), _run(10), _FakeTablebase(), _StubEngine(-500))
    assert (won.status, won.reply_uci, won.slipped) == ("secured", None, None)

    # Still not clearly winning after 10 moves fails a convert card (owner), but no single
    # move slipped: the last move isn't blamed (it may have been the best one).
    gap = await step(None, _eg(TEN, "win"), _run(10), _FakeTablebase(), _StubEngine(-200))
    assert (gap.status, gap.reply_uci, gap.slipped) == ("failed", None, None)


@pytest.mark.asyncio
async def test_hold_fails_after_ten_moves_only_when_lost():
    # A hold card's gap is never a fail, at the limit too (owner, 2026-12-05): eval noise around
    # -100 must not fail correct play. Black to move reads +150 / -150: the user is -150 / +150.
    for cp in (150, -150):
        out = await step(None, _eg(TEN, "draw"), _run(10), _FakeTablebase(), _StubEngine(cp))
        assert (out.status, out.slipped) == ("secured", None)
    lost = await step(None, _eg(TEN, "draw"), _run(10), _FakeTablebase(), _StubEngine(400))
    assert lost.status == "failed" and lost.slipped.ply == 19


@pytest.mark.asyncio
async def test_player_mates():
    fen = "7k/8/6K1/8/8/8/8/1Q6 w - - 0 1"
    out = await step(None, _eg(fen, "win"), ["b1b8"], _FakeTablebase(), _NoEngine())
    assert (out.status, out.reply_uci, out.slipped) == ("secured", None, None)


@pytest.mark.asyncio
async def test_reply_mates_player():
    fen = "4r1k1/8/8/8/8/8/5PPP/1N4K1 w - - 0 1"
    out = await step(None, _eg(fen, "draw"), ["b1c3"], _FakeTablebase(), _StubEngine(0, "e8e1"))
    assert out.status == "failed" and out.reply_uci == "e8e1"
    assert out.slipped.ply == 1 and out.slipped.played_uci == "b1c3"


@pytest.mark.asyncio
async def test_reply_stalemates():
    fen = "8/8/8/8/7p/3q4/2k4P/K7 w - - 0 1"
    held = await step(None, _eg(fen, "draw"), ["h2h3"], _FakeTablebase(), _StubEngine(0, "d3b3"))
    assert (held.status, held.reply_uci, held.slipped) == ("secured", "d3b3", None)
    # A stalemate is no win: a convert card fails (the user reads +400 before the reply)
    conv = await step(None, _eg(fen, "win"), ["h2h3"], _FakeTablebase(), _StubEngine(-400, "d3b3"))
    assert conv.status == "failed"


@pytest.mark.asyncio
async def test_bad_moves_raise():
    for moves in (["e2e4"], ["zz"], ["d1d5", "e8e7"]):  # illegal, garbage, ends on the reply
        with pytest.raises(ValueError):
            await step(None, _eg(KQK, "win"), moves, _FakeTablebase(), _NoEngine())


# Rooks and kings shuffling: the position after e1e2 comes back every 4 plies
_SHUFFLE = ["e1e2", "h8h7", "e2e1", "h7h8"] * 2 + ["e1e2"]


@pytest.mark.asyncio
async def test_player_completes_threefold():
    held = await step(None, _eg(KRKR, "draw"), _SHUFFLE, _FakeTablebase(), _NoEngine())
    assert (held.status, held.reply_uci, held.slipped) == ("secured", None, None)
    conv = await step(None, _eg(KRKR, "win"), _SHUFFLE, _FakeTablebase(), _StubEngine(0))
    assert conv.status == "failed" and conv.slipped.ply == 9


@pytest.mark.asyncio
async def test_reply_completes_threefold():
    # The player's e2e1 (7th ply); the reply h7h8 brings the start position back a third time
    out = await step(None, _eg(KRKR, "draw"), _SHUFFLE[:7], _FakeTablebase(),
                     _StubEngine(0, "h7h8"))
    assert (out.status, out.reply_uci) == ("secured", "h7h8")


@pytest.mark.asyncio
async def test_run_past_the_limit_raises():
    moves = _run(10) + [_BLACK[9], "c4c5"]
    with pytest.raises(ValueError):
        await step(None, _eg(TEN, "win"), moves, _FakeTablebase(), _StubEngine(-500))


@pytest.mark.asyncio
async def test_long_run_rejected_before_replay():
    # Garbage moves: a replay would raise "illegal"/garbage; the length check comes first
    with pytest.raises(ValueError, match="over"):
        await step(None, _eg(TEN, "win"), ["zzzz"] * 21, _FakeTablebase(), _NoEngine())


class _BusySecond:
    """The first search answers (a definite draw, below a convert card's target); the second
    (the best move before the player's) is busy."""

    def __init__(self, cp: int):
        self.cp, self.calls = cp, 0

    async def search(self, board):
        self.calls += 1
        if self.calls > 1:
            raise EngineBusy()
        return self.cp, next(iter(board.legal_moves)).uci()


@pytest.mark.asyncio
async def test_busy_engine_while_checking_the_best_move_is_not_a_verdict():
    # Failing needs the best move before the player's (is it a slip?): if the engine is busy
    # the verdict is unknown, so the request is refused (503) and the move can be resent.
    engine = _BusySecond(0)
    with pytest.raises(EngineBusy):
        await step(None, _eg(MANY, "win"), ["a2a3"], _FakeTablebase(), engine)


class _Scripted:
    """Reads `cp` (side to move) everywhere and names the next move of `script` as best, so a
    run that follows the script always plays the engine's best (and its reply is the script's)."""

    def __init__(self, cp: int, script: list[str]):
        self.cp, self.script, self.calls = cp, script, 0

    async def search(self, board):
        self.calls += 1
        if board.is_game_over():
            return None, None
        n = len(board.move_stack)
        return self.cp, self.script[n] if n < len(self.script) else next(iter(board.legal_moves)).uci()


def _interleaved(player_moves: int) -> list[str]:
    return _run(player_moves) + [_BLACK[player_moves - 1]]  # the script covers the next reply


@pytest.mark.asyncio
async def test_the_engines_best_move_never_fails_the_run():
    # The position was already lost (a slow slide through the gap, then past -300): the move
    # played is the best one at its position, so it isn't the slip. Keep playing.
    engine = _Scripted(400, _interleaved(1))  # Black to move reads +400: the user is lost
    out = await step(None, _eg(TEN, "draw"), _run(1), _FakeTablebase(), engine)
    assert (out.status, out.slipped) == ("playing", None) and out.reply_uci == _BLACK[0]
    assert engine.calls == 2  # the classifying search and the best move before it

    # ... but a move that isn't the best one still fails, with the better move named
    other = _Scripted(400, ["a2a3"] + [""] * 3)  # the engine's best at the start is a2a3
    out = await step(None, _eg(TEN, "draw"), ["b2b3"], _FakeTablebase(), other)
    assert out.status == "failed" and out.slipped.played_uci == "b2b3"
    assert out.slipped.better_uci == "a2a3"


@pytest.mark.asyncio
async def test_a_lost_position_after_best_moves_fails_at_the_limit_without_a_slip():
    for target in ("draw", "win"):
        engine = _Scripted(400, _interleaved(10))
        nine = await step(None, _eg(TEN, target), _run(9), _FakeTablebase(), engine)
        assert nine.status == "playing"
        ten = await step(None, _eg(TEN, target), _run(10), _FakeTablebase(), engine)
        assert (ten.status, ten.reply_uci, ten.slipped) == ("failed", None, None)


@pytest.mark.asyncio
async def test_a_mate_after_the_best_move_blames_no_move():
    # Black's reply mates, but the player's move was the engine's best: no slip to show
    fen = "k7/8/8/8/8/6q1/P4r2/7K w - - 0 1"  # Kh1 has no move; only the pawn can move
    out = await step(None, _eg(fen, "draw"), ["a2a3"], _FakeTablebase(),
                     _Scripted(900, ["a2a3", "g3g2"]))  # ... Qg2#
    assert out.status == "failed" and out.slipped is None


# --- the route ---------------------------------------------------------------------------


def _endgame(uid: int, fen: str, target: str = "win") -> int:
    game_id = _api_game(uid, "2026-11-15 12:00:00", eval_cp=500)
    con = _con()
    try:
        cur = con.execute(
            "INSERT INTO endgames (user_id, game_id, ply, fen_start, target, actual, played_uci,"
            " played_san, best_uci, best_san, line, ending_type, detector_version, created_at)"
            " VALUES (?, ?, 41, ?, ?, 'draw', 'a1a2', 'Ra2', 'a1a8', 'Ra8', '[]', 'pawn', 1,"
            " '2026-12-01 00:00:00')",
            (uid, game_id, fen, target),
        )
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _move(h, eid: int, moves: list[str]):
    return client.post(f"/api/endgames/{eid}/move", headers=h, json={"moves": moves})


def test_route_move(monkeypatch):
    h, uid = _user("eg_run_route")
    eid = _endgame(uid, MANY)
    monkeypatch.setattr(app.state, "play_engine", _StubEngine(-500))
    r = _move(h, eid, ["a2a3"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "playing" and body["slipped"] is None
    assert body["reply_uci"]

    assert _move(h, eid, ["a2a5"]).status_code == 400
    assert _move(h, eid, ["zzzz"]).status_code == 400
    assert _move(h, eid, ["nonsense"]).status_code == 422  # not 4-5 characters
    assert _move(h, eid, []).status_code == 422

    other, _ = _user("eg_run_other")
    assert _move(other, eid, ["a2a3"]).status_code == 404
    assert _move(h, 999_999, ["a2a3"]).status_code == 404


def test_route_rejects_long_runs_without_engine(monkeypatch):
    h, uid = _user("eg_run_long")
    eid = _endgame(uid, MANY)
    monkeypatch.setattr(app.state, "play_engine", _NoEngine())
    assert _move(h, eid, ["a2a3"] * 21).status_code == 422
    assert _move(h, eid, ["a2a3q7"]).status_code == 422
    assert _move(h, eid, ["a2a"]).status_code == 422


def test_route_engine_busy(monkeypatch):
    h, uid = _user("eg_run_busy")
    eid = _endgame(uid, MANY)

    class _Busy:
        async def search(self, board):
            raise EngineBusy()

    monkeypatch.setattr(app.state, "play_engine", _Busy())
    r = _move(h, eid, ["a2a3"])
    assert r.status_code == 503
    assert r.json()["detail"] == "engine busy"
