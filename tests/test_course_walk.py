"""The course walk: a builder walk from a named line's entry point (opening courses, task 2)."""
import chess
import pytest

from app.services.course_walk import course_walk, next_target, variation_counts
from app.services.repertoire_builder import Gap, Walk, walk


def key_after(*sans: str) -> str:
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board.epd()


def ucis(*sans: str) -> list[str]:
    board = chess.Board()
    out = []
    for san in sans:
        move = board.parse_san(san)
        out.append(move.uci())
        board.push(move)
    return out


START = key_after()


def test_start_resets_likelihood():
    repertoire = {START: "e2e4", key_after("e4", "e5"): "g1f3"}
    replies = {
        key_after("e4"): [("e7e5", 40), ("c7c5", 60)],
        key_after("e4", "e5", "Nf3"): [("b8c6", 98), ("d7d6", 2)],
    }
    d6 = key_after("e4", "e5", "Nf3", "d6")
    from_start = walk("white", repertoire, replies, 10, floor=0.01, start=ucis("e4", "e5"))
    gap = next(g for g in from_start.gaps if g.key == d6)
    assert gap.likelihood == pytest.approx(0.02)
    assert gap.line == ucis("e4", "e5", "Nf3", "d6")  # still from the initial position
    assert from_start.likelihood[key_after("e4", "e5")] == 1.0
    # From the initial position 1.e4 e5 is 40%, so 2...d6 is 0.8%: out of scope
    whole = walk("white", repertoire, replies, 10, floor=0.01, start=())
    assert d6 not in {g.key for g in whole.gaps}


def test_spine_overrides_repertoire():
    repertoire = {START: "e2e4", key_after("e4", "e5"): "g1f3"}
    replies = {
        key_after("e4", "e5", "Nc3"): [("g8f6", 60), ("b8c6", 40)],
        key_after("e4", "e5", "Nf3"): [("b8c6", 100)],
    }
    w = course_walk("white", ucis("e4", "e5", "Nc3"), 2, repertoire, replies, 10)
    assert {g.key for g in w.gaps} == {key_after("e4", "e5", "Nc3", "Nf6"),
                                       key_after("e4", "e5", "Nc3", "Nc6")}
    assert key_after("e4", "e5", "Nf3") not in w.likelihood


def test_spine_gap_first():
    # Caro-Kann spine for White: 1...c6 is less likely than 1...e5, both gaps at move 2
    replies = {key_after("e4"): [("e7e5", 60), ("c7c6", 40)]}
    w = course_walk("white", ucis("e4", "c6"), 1, {START: "e2e4"}, replies, 10)
    assert [g.key for g in w.gaps] == [key_after("e4", "c6"), key_after("e4", "e5")]


def test_spine_extension_gaps_first():
    # Spine ends on the user's move: the replies to it come before shallower side lines
    spine = ucis("e4", "e5", "Nc3", "Nf6", "f4")
    replies = {
        key_after("e4", "e5", "Nc3"): [("g8f6", 50), ("b8c6", 50)],
        key_after("e4", "e5", "Nc3", "Nf6", "f4"): [("d7d5", 70), ("e5f4", 30)],
    }
    learned = {START: "e2e4", key_after("e4", "e5"): "b1c3",
               key_after("e4", "e5", "Nc3", "Nf6"): "f2f4"}
    w = course_walk("white", spine, 3, learned, replies, 10)
    assert [g.key for g in w.gaps] == [
        key_after("e4", "e5", "Nc3", "Nf6", "f4", "d5"),
        key_after("e4", "e5", "Nc3", "Nf6", "f4", "exf4"),
        key_after("e4", "e5", "Nc3", "Nc6"),
    ]


def _two_branch_walk():
    replies = {key_after("e4"): [("e7e5", 60), ("c7c5", 40)]}
    return course_walk("white", ucis("e4"), 1, {START: "e2e4"}, replies, 10)


def test_next_target_prefers_current_line():
    w = _two_branch_walk()
    assert next_target(w, ucis("e4", "c5")) == ucis("e4", "c5")
    assert next_target(w, ucis("e4")) == ucis("e4", "e5")  # first gap extending it
    assert next_target(w, ucis("d4")) == ucis("e4", "e5")  # none extend it: first overall


def test_next_target_none_when_complete():
    assert next_target(Walk(), ucis("e4")) is None
    repertoire = {START: "e2e4", key_after("e4", "e5"): "g1f3", key_after("e4", "c5"): "g1f3"}
    replies = {key_after("e4"): [("e7e5", 60), ("c7c5", 40)]}
    w = course_walk("white", ucis("e4"), 1, repertoire, replies, 2)
    assert w.gaps == []
    assert next_target(w, []) is None


def _gap(line):
    return Gap(key="", line=line, likelihood=0.1, last_reply=None, last_share=None, my_games=0)


def test_variation_counts():
    # Prepared: the root, 1.e4 e5 and 1.e4 c5; open: 2...Nc6 and 2...d6 after 1.e4 e5 2.Nf3.
    # Leaves: 1.e4 c5 (prepared), 2...Nc6 and 2...d6 (gaps)
    w = Walk(
        gaps=[_gap(["e2e4", "e7e5", "g1f3", "b8c6"]), _gap(["e2e4", "e7e5", "g1f3", "d7d6"])],
        prepared_lines=[([], 1.0), (["e2e4", "e7e5"], 0.6), (["e2e4", "c7c5"], 0.4)],
    )
    assert variation_counts(w) == (1, 3)


def test_spine_replies_always_followed():
    # Black's spine: 1.e4 c5 2.Nf3 d6 3.b4?! — 3.b4 is 0.5% of games, and there's
    # no data after 3...cxb4; the walk still reaches the spine's end
    spine = ucis("e4", "c5", "Nf3", "d6", "b4", "cxb4", "a3")
    replies = {
        START: [("e2e4", 100)],
        key_after("e4", "c5"): [("g1f3", 100)],
        key_after("e4", "c5", "Nf3", "d6"): [("d2d4", 198), ("b2b4", 1), ("a2a4", 1)],
    }
    learned = {key_after("e4"): "c7c5", key_after("e4", "c5", "Nf3"): "d7d6",
               key_after("e4", "c5", "Nf3", "d6", "b4"): "c5b4"}
    w = course_walk("black", spine, 2, learned, replies, 10)
    end = key_after("e4", "c5", "Nf3", "d6", "b4", "cxb4", "a3")
    assert w.gaps[0].key == end
    assert w.gaps[0].line == spine
    b4 = key_after("e4", "c5", "Nf3", "d6", "b4")
    assert w.likelihood[b4] == pytest.approx(0.005)  # its real share, below the floor
    assert w.likelihood[end] == pytest.approx(0.005)  # no data: the parent's likelihood
    assert key_after("e4", "c5", "Nf3", "d6", "b4", "cxb4") in w.missing  # still fetched
    # Other replies keep the floor: a 0.5% non-spine reply is out
    assert key_after("e4", "c5", "Nf3", "d6", "a4") not in w.likelihood


def test_fresh_course_has_nothing_learned():
    # An empty repertoire: 1.e4 (before the entry) and the first spine user
    # position after it are the gaps
    spine = ucis("e4", "e5", "Nc3")
    replies = {key_after("e4"): [("e7e5", 100)]}
    w = course_walk("white", spine, 1, {}, replies, 10)
    assert [g.key for g in w.gaps] == [START, key_after("e4", "e5")]
    assert variation_counts(w) == (0, 1)


def test_spine_before_entry_is_gaps_first():
    # Vienna, entry after 2.Nc3, no reply data yet: 1.e4 and 2.Nc3 are the gaps
    spine = ucis("e4", "e5", "Nc3")
    w = course_walk("white", spine, 3, {}, {}, 6)
    assert [g.line for g in w.gaps] == [[], ucis("e4", "e5")]
    assert all(g.likelihood == 1.0 for g in w.gaps)
    assert next_target(w, []) == []
    assert variation_counts(w) == (0, 1)
    # Once the spine's moves are in the repertoire those gaps go
    learned = {START: "e2e4", key_after("e4", "e5"): "b1c3"}
    w = course_walk("white", spine, 3, learned, {}, 6)
    assert w.gaps == []
    # A different repertoire move there is no help: still a gap
    w = course_walk("white", spine, 3, {START: "d2d4"}, {}, 6)
    assert [g.line for g in w.gaps] == [[], ucis("e4", "e5")]


def test_spine_before_entry_black():
    # Black's Najdorf spine, entry after 1.e4 c5: the first user ply is 1...c5
    spine = ucis("e4", "c5", "Nf3", "d6")
    w = course_walk("black", spine, 2, {}, {}, 6)
    assert w.gaps[0].line == ucis("e4")
    assert w.gaps[0].key == key_after("e4")
    assert variation_counts(w) == (0, 1)


def _long_line(plies: int) -> list[str]:
    """A legal line of `plies` moves with no position repeated (first fresh move by uci)."""
    board = chess.Board()
    seen = {board.epd()}
    line = []
    for _ in range(plies):
        for move in sorted(board.legal_moves, key=lambda m: m.uci()):
            board.push(move)
            if board.epd() not in seen and not board.is_game_over():
                seen.add(board.epd())
                line.append(move.uci())
                break
            board.pop()
    assert len(line) == plies
    return line


def _learned(color: str, line: list[str]) -> dict[str, str]:
    user_turn = chess.WHITE if color == "white" else chess.BLACK
    board = chess.Board()
    out = {}
    for move in line:
        if board.turn == user_turn:
            out[board.epd()] = move
        board.push_uci(move)
    return out


def test_go_deeper_past_move_15_has_a_gap():
    # Depth 16, the spine learned through move 15: White's 16th move (ply 30) is a gap
    spine = _long_line(30)
    w = course_walk("white", spine, 2, _learned("white", spine), {}, 16)
    assert [g.line for g in w.gaps] == [spine]


def test_long_spine_followed_to_its_end():
    spine = _long_line(36)
    w = course_walk("white", spine, 2, _learned("white", spine), {}, 19)
    assert [g.line for g in w.gaps] == [spine]
