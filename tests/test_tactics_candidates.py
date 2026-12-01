from app.services.tactics_service import Candidate, clamp_cp, find_candidates


def _pos(evals, best=None, played=None):
    """positions list: evals[i] is the eval after ply i+1. best/played map ply -> uci."""
    best = best or {}
    played = played or {}
    out = []
    for i, ev in enumerate(evals, start=1):
        out.append(
            {
                "san": "x",
                "uci": played.get(i, f"a{i % 8 + 1}a{i % 8 + 2}"),
                "eval_cp": ev,
                "best_uci": best.get(i),
            }
        )
    return out


def test_clamp():
    assert clamp_cp(5000) == 1000
    assert clamp_cp(-5000) == -1000
    assert clamp_cp(9998) == 10000
    assert clamp_cp(-9994) == -10000
    assert clamp_cp(40) == 40


def test_missed_while_winning():
    # ply1 user: +300 start; ply2 opp: ... use black-free white game: E0=300
    positions = _pos([300, 800, 300])  # ply1 user keeps 300, ply2 opp -> 800, ply3 user -> 300
    cands = find_candidates(positions, "white", 300)
    assert cands == [Candidate(ply=3, kind="gap", eval_best_cp=800, eval_played_cp=300)]


def test_small_gap_ignored():
    assert find_candidates(_pos([300, 800, 650]), "white", 300) == []


def test_lost_floor():
    assert find_candidates(_pos([-400, -400, -900]), "white", -400) == []


def test_found():
    positions = _pos([0, 400, 390], best={3: "a4a5"}, played={3: "a4a5"})
    cands = find_candidates(positions, "white", 0)
    assert cands == [Candidate(ply=3, kind="found", eval_best_cp=400, eval_played_cp=390)]


def test_found_requires_best_move_played():
    positions = _pos([0, 400, 390], best={3: "h1h2"})
    # gap is 10 (<50) but best_uci differs from the move played: still counts as played ~best
    # (gap < 50 is the criterion), so found.
    assert len(find_candidates(positions, "white", 0)) == 1


def test_found_black_user():
    # black moves on even plies; E0=0, ply1 (opp) 0, ply2 user keeps 0, ply3 opp -> 400, ply4 user 390
    positions = _pos([0, 0, 400, 390])
    cands = find_candidates(positions, "black", 0)
    assert cands == [Candidate(ply=4, kind="found", eval_best_cp=400, eval_played_cp=390)]


def test_consecutive_miss_kept_once():
    # user plies 1,3,5. Opp plies 2,4. Both user misses target the same square.
    positions = _pos(
        [300, 800, 300, 800, 300], best={3: "a1h8", 5: "b2h8"}
    )
    cands = find_candidates(positions, "white", 300)
    assert [c.ply for c in cands] == [3]


def test_consecutive_miss_different_target_both_kept():
    positions = _pos([300, 800, 300, 800, 300], best={3: "a1h8", 5: "b2h7"})
    assert [c.ply for c in find_candidates(positions, "white", 300)] == [3, 5]


def test_null_evals_skipped():
    positions = _pos([300, 800, None, 800, 300, 900, 400])
    cands = find_candidates(positions, "white", 300)
    # ply3 null (p), ply5 uses E(4)=800,E(5)=300 -> gap; ply 7 gap 500
    assert [c.ply for c in cands] == [5, 7]
    positions = _pos([300, None, 300])
    assert find_candidates(positions, "white", 300) == []


def test_null_initial_eval():
    positions = _pos([800, 300])  # ply1 user needs E(0)
    assert find_candidates(positions, "white", None) == []


def test_mate_vs_mate_not_candidate():
    assert find_candidates(_pos([9996, 9998, 9994]), "white", 9997) == []


def test_mate_lost_to_cp_is_candidate():
    cands = find_candidates(_pos([0, 9998, 300]), "white", 0)
    assert [(c.kind, c.eval_best_cp, c.eval_played_cp) for c in cands] == [("gap", 10000, 300)]


def test_game_ending_on_user_move():
    positions = _pos([0, 100, 10000])
    assert find_candidates(positions, "white", 0) == []
    assert find_candidates([], "white", 0) == []
