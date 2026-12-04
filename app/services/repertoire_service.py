"""
The opening tree built from a user's games, and the repertoire suggested
from it (specs/features/02-openings, design D3; R2.1-R2.3, R2.5).

Pure functions on plain data, so they're tested on hand-made games and the
routes (task 6) only load games and the opening book and call them.

Positions are keyed by board.epd() (placement, side to move, castling, en
passant only when a capture is legal), the key used across Phase 2, so a
position reached through two move orders is one node.
"""
from collections import Counter, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

import chess

from .analysis_service import win_prob

START_KEY = chess.Board().epd()

# Defaults from the spec: a position needs this many of the user's games to
# be part of the suggested repertoire, which stops after move 15.
MIN_GAMES = 3
MAX_PLY = 30
# Average win-% the user's usual move gives away compared with the engine's
# best move before the suggestion offers the better move (R2.3).
WORSE_WINPROB = 10.0

Theory = Mapping[tuple[str, str], str]  # (position key, move uci) -> named line
Names = Mapping[str, tuple[str, str]]   # position key -> (eco, name)


@dataclass
class TreeGame:
    """What the tree needs from one analyzed game."""
    user_color: str             # "white" | "black"
    result: str                 # "1-0" | "0-1" | "1/2-1/2" | "*"
    positions: list[dict]       # AnalyzedGame.positions, decoded
    initial_eval_cp: int | None = None


@dataclass
class Edge:
    """A move played from a node, aggregated over the user's games."""
    uci: str
    san: str
    child_key: str
    count: int = 0
    wins: int = 0
    draws: int = 0
    losses: int = 0
    theory_line: str | None = None   # named line it's on, None if off-book
    # For the user's own moves with stored evals: win-% given away compared
    # with the position before, and the engine's preferred moves there.
    drops: list[float] = field(default_factory=list)
    best_ucis: Counter = field(default_factory=Counter)

    @property
    def score(self) -> float:
        """Points per game from the user's side (win 1, draw 0.5)."""
        return (self.wins + 0.5 * self.draws) / self.count if self.count else 0.0

    @property
    def avg_drop(self) -> float | None:
        return sum(self.drops) / len(self.drops) if self.drops else None


@dataclass
class Node:
    key: str
    user_to_move: bool
    moves: dict[str, Edge] = field(default_factory=dict)


@dataclass
class Suggestion:
    """The suggested repertoire move in one of the user's positions."""
    position_key: str
    ply: int                     # plies played before this position
    move_uci: str
    move_san: str
    games: int                   # how often the user played it here
    score: float
    parent_key: str | None       # the user's previous repertoire position on the line
    opening: tuple[str, str] | None   # (eco, name), inherited from the last named position
    theory_line: str | None      # named line the move is on, None if off-book
    # When the move is off-book: every theory move from this position,
    # (uci, line), the ones the user has played first.
    theory_alternatives: list[tuple[str, str]]
    avg_drop: float | None       # average win-% given away, when evals exist
    better_uci: str | None       # engine's move, when the usual one is clearly worse


def _outcome(result: str, user_color: str) -> str | None:
    if result == "1/2-1/2":
        return "draw"
    if result in ("1-0", "0-1"):
        won = (result == "1-0") == (user_color == "white")
        return "win" if won else "loss"
    return None


def build_tree(
    games: Iterable[TreeGame],
    color: str,
    theory: Theory | None = None,
    max_ply: int = MAX_PLY,
) -> dict[str, Node]:
    """
    The opening tree of the user's games with `color`, up to `max_ply` plies.
    Each game counts once per edge, even if it passes the same position twice.
    """
    theory = theory or {}
    user_is_white = color == "white"
    tree: dict[str, Node] = {}

    def node_for(board: chess.Board) -> Node:
        key = board.epd()
        node = tree.get(key)
        if node is None:
            node = Node(key=key, user_to_move=(board.turn == chess.WHITE) == user_is_white)
            tree[key] = node
        return node

    for game in games:
        if game.user_color != color:
            continue
        outcome = _outcome(game.result, game.user_color)
        board = chess.Board()
        node = node_for(board)
        seen: set[tuple[str, str]] = set()
        prev_eval = game.initial_eval_cp

        for entry in game.positions[:max_ply]:
            try:
                move = chess.Move.from_uci(entry["uci"])
                san = board.san(move)
            except (ValueError, KeyError):
                break  # stored data shouldn't be corrupt; stop rather than guess
            users_move = node.user_to_move
            board.push(move)
            child = node_for(board)

            edge = node.moves.get(move.uci())
            if edge is None:
                edge = Edge(uci=move.uci(), san=san, child_key=child.key,
                            theory_line=theory.get((node.key, move.uci())))
                node.moves[move.uci()] = edge
            if (node.key, move.uci()) not in seen:
                seen.add((node.key, move.uci()))
                edge.count += 1
                if outcome == "win":
                    edge.wins += 1
                elif outcome == "draw":
                    edge.draws += 1
                elif outcome == "loss":
                    edge.losses += 1
                eval_after = entry.get("eval_cp")
                if users_move and prev_eval is not None and eval_after is not None:
                    edge.drops.append(max(0.0, win_prob(prev_eval) - win_prob(eval_after)))
                    if entry.get("best_uci"):
                        edge.best_ucis[entry["best_uci"]] += 1

            prev_eval = entry.get("eval_cp")
            node = child

    if START_KEY not in tree:
        tree[START_KEY] = Node(key=START_KEY, user_to_move=user_is_white)
    return tree


def _theory_by_position(theory: Theory) -> dict[str, list[tuple[str, str]]]:
    index: dict[str, list[tuple[str, str]]] = {}
    for (key, uci), line in theory.items():
        index.setdefault(key, []).append((uci, line))
    return index


def suggest(
    tree: dict[str, Node],
    color: str,
    min_games: int = MIN_GAMES,
    max_ply: int = MAX_PLY,
    worse_winprob: float = WORSE_WINPROB,
    theory: Theory | None = None,
    names: Names | None = None,
) -> list[Suggestion]:
    """
    The suggested repertoire, parents before children (line order).

    From the start position, follow only edges played in at least
    `min_games` games: at the user's turn take their most-played move (ties
    broken by results, then by move for a stable order); at the opponent's
    turn follow every such reply. A position reached again through another
    move order is suggested once, under the line that reached it first.
    """
    names = names or {}
    theory_index = _theory_by_position(theory or {})
    suggestions: list[Suggestion] = []
    visited: set[str] = set()
    # (position key, plies played, parent repertoire key, inherited opening name)
    queue: deque[tuple[str, int, str | None, tuple[str, str] | None]] = deque(
        [(START_KEY, 0, None, None)]
    )

    while queue:
        key, ply, parent_key, opening = queue.popleft()
        if key in visited or ply >= max_ply:
            continue
        visited.add(key)
        node = tree.get(key)
        if node is None:
            continue
        opening = names.get(key, opening)
        common = [e for e in node.moves.values() if e.count >= min_games]
        if not common:
            continue

        if node.user_to_move:
            edge = max(common, key=lambda e: (e.count, e.score, e.uci))
            avg_drop = edge.avg_drop
            better_uci = None
            if avg_drop is not None and avg_drop >= worse_winprob:
                others = [(n, uci) for uci, n in edge.best_ucis.items() if uci != edge.uci]
                better_uci = max(others)[1] if others else None
            alternatives: list[tuple[str, str]] = []
            if edge.theory_line is None:
                played = {uci: e.count for uci, e in node.moves.items()}
                alternatives = sorted(
                    theory_index.get(key, []),
                    key=lambda item: (-played.get(item[0], 0), item[0]),
                )
            suggestions.append(Suggestion(
                position_key=key, ply=ply, move_uci=edge.uci, move_san=edge.san,
                games=edge.count, score=edge.score, parent_key=parent_key,
                opening=opening, theory_line=edge.theory_line,
                theory_alternatives=alternatives, avg_drop=avg_drop, better_uci=better_uci,
            ))
            queue.append((edge.child_key, ply + 1, key, opening))
        else:
            for edge in sorted(common, key=lambda e: (-e.count, e.uci)):
                queue.append((edge.child_key, ply + 1, parent_key, opening))

    return suggestions


def _board_at(key: str) -> chess.Board:
    """A board for a position key (board.epd(); move counters don't matter here)."""
    board = chess.Board()
    board.set_epd(key)
    return board


def reachable(color: str, accepted: Mapping[str, str]) -> dict[str, str | None]:
    """
    Which accepted positions the repertoire still leads to, each with the
    user's previous repertoire position on the first line that reaches it
    (None for a starting position).

    `accepted` maps the user's positions to their chosen move (uci). From the
    start, follow the chosen move at the user's turn and every legal reply
    at the opponent's turn. A White repertoire starts at the initial
    position; a Black one at each position after White's first move.
    Positions not returned are cut off, e.g. after replacing a move higher
    up, and should be removed with their cards.
    """
    parents: dict[str, str | None] = {}
    queue: deque[tuple[str, str | None]] = deque()

    if color == "white":
        if START_KEY in accepted:
            queue.append((START_KEY, None))
    else:
        board = chess.Board()
        for move in board.legal_moves:
            board.push(move)
            key = board.epd()
            board.pop()
            if key in accepted:
                queue.append((key, None))

    while queue:
        key, parent = queue.popleft()
        if key in parents:
            continue
        parents[key] = parent
        board = _board_at(key)
        try:
            board.push(chess.Move.from_uci(accepted[key]))
        except ValueError:
            continue
        if not board.is_valid() or board.is_game_over():
            continue
        for reply in list(board.legal_moves):
            board.push(reply)
            child = board.epd()
            board.pop()
            if child in accepted and child not in parents:
                queue.append((child, key))
    return parents


def hidden_ancestors(
    color: str, moves: Mapping[str, str], course_ids: Mapping[str, int | None]
) -> dict[str, int]:
    """
    Hidden moves (no course) that a course move's line passes through, each
    with the course to adopt it: a course's moves must be reached through its
    own moves, or the course plays something else there and cuts off what it
    taught below. `moves` is every repertoire row's key -> uci (hidden ones
    included), `course_ids` key -> course id or None. Where several courses'
    moves lie below one, the lowest course id (the oldest) takes it.
    """
    parents = reachable(color, moves)
    adopt: dict[str, int] = {}
    trained = sorted((cid, key) for key, cid in course_ids.items() if cid is not None)
    for cid, key in trained:
        node = parents.get(key)
        while node is not None:
            if course_ids.get(node) is None:
                adopt.setdefault(node, cid)
            node = parents[node]
    return adopt


def cut_off(
    color: str, moves: Mapping[str, str], course_ids: Mapping[str, int | None]
) -> list[str]:
    """Course moves the course moves alone don't reach from the start (should be none)."""
    trained = {key: moves[key] for key, cid in course_ids.items() if cid is not None}
    reached = reachable(color, trained)
    return sorted(key for key in trained if key not in reached)


def line_to(
    key: str, accepted: Mapping[str, str], parents: Mapping[str, str | None]
) -> list[str] | None:
    """
    The moves (uci) from the start position to a repertoire position, using
    the parents from reachable(): each parent's accepted move, then the
    opponent reply that leads on. None if the position isn't reached.
    """
    if key not in parents:
        return None
    chain = []
    node: str | None = key
    while node is not None:
        chain.append(node)
        node = parents[node]
    chain.reverse()

    moves: list[str] = []
    board = chess.Board()
    first = chain[0]
    if board.epd() != first:
        # A Black repertoire starts after White's first move: find it.
        reply = _move_between(board, first)
        if reply is None:
            return None
        moves.append(reply.uci())
        board.push(reply)
    for current, nxt in zip(chain, chain[1:], strict=False):
        own = chess.Move.from_uci(accepted[current])
        moves.append(own.uci())
        board.push(own)
        reply = _move_between(board, nxt)
        if reply is None:
            return None
        moves.append(reply.uci())
        board.push(reply)
    return moves


def _move_between(board: chess.Board, target_key: str) -> chess.Move | None:
    """The legal move from `board` that reaches `target_key`, if there is one."""
    for move in board.legal_moves:
        board.push(move)
        hit = board.epd() == target_key
        board.pop()
        if hit:
            return move
    return None


# --- checking games against the repertoire (design D6; R6.1-R6.3) ---------

@dataclass
class Deviation:
    """The first point where a game left the user's repertoire."""
    ply: int                  # 1-based ply of the move that left it
    side: str                 # "user" | "opponent"
    position_key: str         # the position before that move
    expected_uci: str | None  # the repertoire move, for a user deviation
    played_uci: str


def _repertoire_replies(board: chess.Board, repertoire: Mapping[str, str]) -> set[str]:
    """The repertoire positions one move from `board` (the opponent to move)."""
    keys = set()
    for move in board.legal_moves:
        board.push(move)
        if board.epd() in repertoire:
            keys.add(board.epd())
        board.pop()
    return keys


def follow_repertoire(
    positions: list[dict], color: str, repertoire: Mapping[str, str]
) -> tuple[Deviation | None, int]:
    """
    Replay a game (AnalyzedGame.positions, decoded) against one colour's
    repertoire (position key -> the user's move, uci). Returns where it
    first left the repertoire (None if it never did) and how many plies it
    followed the repertoire before stopping (R7).

    - The user's turn in a repertoire position, with another move: a user
      deviation.
    - The user's turn in a position the repertoire doesn't have: the game
      went past the prepared part. No deviation.
    - The opponent's turn where some reply leads to a repertoire position,
      but the one played doesn't: an opponent deviation. If no reply does,
      the repertoire ends here: no deviation.

    The plies followed are those before the move where the walk stopped, or
    the whole game if it ended inside the repertoire.
    """
    if not repertoire:
        return None, 0
    user_turn = chess.WHITE if color == "white" else chess.BLACK
    board = chess.Board()
    for ply, entry in enumerate(positions, start=1):
        followed = ply - 1
        key = board.epd()
        try:
            move = chess.Move.from_uci(entry["uci"])
        except (KeyError, TypeError, ValueError):
            return None, followed
        if move not in board.legal_moves:
            return None, followed
        if board.turn == user_turn:
            expected = repertoire.get(key)
            if expected is None:
                return None, followed
            if move.uci() != expected:
                return Deviation(ply, "user", key, expected, move.uci()), followed
            board.push(move)
        else:
            covered = _repertoire_replies(board, repertoire)
            if not covered:
                return None, followed
            board.push(move)
            if board.epd() not in covered:
                return Deviation(ply, "opponent", key, None, move.uci()), followed
        if board.is_game_over():
            return None, ply
    return None, len(positions)


def first_deviation(
    positions: list[dict], color: str, repertoire: Mapping[str, str]
) -> Deviation | None:
    """Where a game first left the repertoire, or None (see follow_repertoire)."""
    return follow_repertoire(positions, color, repertoire)[0]


def punish_move(
    positions: list[dict],
    ply: int,
    initial_eval_cp: int | None,
    threshold: float,
    min_before: float,
) -> str | None:
    """
    The engine's best reply to the opponent's move at `ply` (1-based), when
    that move was a blunder by the rule detect_blunders uses, seen from the
    opponent's side: their win-% dropped by `threshold` from at least
    `min_before`. Evals are stored from the user's side, so the opponent's
    drop is the user's gain. None without stored evals or a next position.
    """
    i = ply - 1
    if i < 0 or i + 1 >= len(positions):
        return None
    before = positions[i - 1].get("eval_cp") if i > 0 else initial_eval_cp
    after = positions[i].get("eval_cp")
    if before is None or after is None:
        return None
    opponent_before = 100.0 - win_prob(before)
    gain = win_prob(after) - win_prob(before)
    if gain >= threshold and opponent_before >= min_before:
        return positions[i + 1].get("best_uci")
    return None


# --- which course a move belongs to (specs/features/app-structure/course-openings.md) ---

@dataclass(frozen=True)
class CourseRef:
    """What course_of() needs from one course of the move's colour."""
    id: int
    created_at: object        # anything ordered (a datetime); the oldest wins a tie
    entry_key: str            # the position after spine_uci[:entry_ply]
    spine_keys: frozenset[str]  # the positions before each move of spine_uci[:entry_ply]


def course_ref(course_id: int, created_at, spine_uci: list[str], entry_ply: int) -> CourseRef:
    """A CourseRef from a course's stored fields (the spine's moves, uci)."""
    board = chess.Board()
    keys = []
    for uci in spine_uci[:entry_ply]:
        keys.append(board.epd())
        board.push(chess.Move.from_uci(uci))
    return CourseRef(course_id, created_at, board.epd(), frozenset(keys))


def course_of(line_keys: list[str], courses: list[CourseRef]) -> int | None:
    """
    The course a repertoire move belongs to. `line_keys` are the positions on
    the move's line from the start, ending with the position the move is
    played in. A course claims it when its entry position lies on that line,
    or when the move is played on its spine before the entry. Several: the
    oldest course. None: no course claims it.
    """
    if not line_keys:
        return None
    on_line = set(line_keys)
    claims = [c for c in courses
              if c.entry_key in on_line or line_keys[-1] in c.spine_keys]
    if not claims:
        return None
    return min(claims, key=lambda c: (c.created_at, c.id)).id
