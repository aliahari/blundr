"""
SQLAlchemy ORM models for persistent storage.

Users own analyzed games; analyzed games own blunders; each blunder has one
or two spaced-repetition review cards ("avoid" and "punish"). Review cards
are generic over the kind of training item they drill (see ReviewCard), so
later training kinds reuse the same queue. ReviewLog
keeps the raw review history so progress tracking can be built on top later
without a schema change.
"""
from datetime import UTC, datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


def utcnow() -> datetime:
    """Timezone-aware UTC now (SQLite stores it naive but consistently UTC)."""
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("ix_users_provider", "auth_provider", "provider_user_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    lichess_username: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Profile
    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Sync preferences
    sync_game_types: Mapped[str] = mapped_column(
        String(200), default='["rapid", "blitz"]'  # JSON list of Lichess perf types
    )
    sync_days_back: Mapped[int] = mapped_column(Integer, default=7)
    # Learning preferences: how many never-reviewed blunders may enter the
    # queue per day (0 pauses new intake; seen cards are always served)
    max_new_per_day: Mapped[int] = mapped_column(Integer, default=10)
    # Last successful sync — non-forced syncs are skipped within 24h of this
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # The app's owner: can write opening explanations and see reports
    # (specs/features/02-openings, D4). Set by hand; there is no sign-up path.
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # Sign in with Lichess (specs/features/lichess-sign-in/design.md): the
    # account's provider and its id there (Lichess ids are lowercase), the
    # user's Lichess token encrypted with LICHESS_TOKEN_KEY, when it expires,
    # and their Lichess ratings per speed as JSON ({"blitz": 1650, ...}).
    auth_provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    provider_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lichess_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    lichess_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    lichess_ratings: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The builder's coverage goal per colour: prepare positions reached in
    # at least 1 game in N (specs/features/02-openings/repertoire-builder.md)
    goal_white: Mapped[int] = mapped_column(Integer, default=20, server_default="20")
    goal_black: Mapped[int] = mapped_column(Integer, default=20, server_default="20")
    # The builder's depth per colour: prepare up to your move at move N (the
    # goal columns above are no longer used; repertoire-builder.md, "Revisions")
    depth_white: Mapped[int] = mapped_column(Integer, default=6, server_default="6")
    depth_black: Mapped[int] = mapped_column(Integer, default=6, server_default="6")
    # Daily rings (specs/features/app-structure/daily-rings.md): the user's
    # goals per area, and their IANA time zone ("today" starts at their midnight)
    goal_tactics: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    goal_openings: Mapped[int] = mapped_column(Integer, default=5, server_default="5")
    goal_endgames: Mapped[int] = mapped_column(Integer, default=3, server_default="3")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    # When the user finished or skipped onboarding (specs/features/redesign);
    # NULL = /welcome is still to be shown
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    games: Mapped[list["AnalyzedGame"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class AnalyzedGame(Base):
    """A Lichess game that has been through engine analysis for a user."""

    __tablename__ = "analyzed_games"
    __table_args__ = (UniqueConstraint("user_id", "lichess_game_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    lichess_game_id: Mapped[str] = mapped_column(String(16), index=True)
    lichess_username: Mapped[str] = mapped_column(String(50))  # which account was analyzed
    user_color: Mapped[str] = mapped_column(String(5))  # "white" | "black"
    white_name: Mapped[str] = mapped_column(String(50))
    black_name: Mapped[str] = mapped_column(String(50))
    result: Mapped[str] = mapped_column(String(8))
    played_at: Mapped[datetime] = mapped_column(DateTime)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Move data kept from the analysis (specs/features/01-foundations, D3).
    # JSON list, one entry per ply: {san, uci, eval_cp, best_uci} — eval_cp
    # is the eval AFTER the move from user_color's POV, best_uci the
    # engine's pick in the position BEFORE it. FENs come from replaying.
    # Games analyzed before Phase 1 get their moves later from Lichess
    # (backfill_service): for those, eval_cp and best_uci are None in every
    # entry and initial_eval_cp stays NULL, so readers must handle None. A
    # game Lichess no longer has keeps positions NULL.
    positions: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_moves: Mapped[int | None] = mapped_column(Integer, nullable=True)  # moves the user made
    speed: Mapped[str | None] = mapped_column(String(16), nullable=True)  # Lichess speed: blitz, rapid...
    # Eval of the starting position, so the first move's drop can be
    # computed from `positions` alone.
    initial_eval_cp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Checking the game against the user's opening repertoire (Phase 2, R7):
    # the ply where it left the repertoire, NULL if it never did. NULL in
    # repertoire_checked_at means "not checked yet", which tells the two apart.
    repertoire_exit_ply: Mapped[int | None] = mapped_column(Integer, nullable=True)
    repertoire_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # How many plies the game followed the repertoire, whether or not it
    # left it (the repertoire-depth chart, R7.2). Set when it's checked.
    repertoire_plies: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The tactics detector version this game was last checked with (Phase 3);
    # NULL = never checked.
    tactics_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # How the game ended, Lichess's `status` (mate, resign, outoftime, timeout,
    # draw, stalemate...; specs/features/04-endgames, D2). NULL = not known
    # yet (older games get it from the move backfill), "unknown" = Lichess
    # no longer has the game.
    termination: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # The endgame detector version this game was last checked with (Phase 4,
    # D3); NULL = never checked.
    endgames_version: Mapped[int | None] = mapped_column(Integer, nullable=True)

    user: Mapped[User] = relationship(back_populates="games")
    blunders: Mapped[list["Blunder"]] = relationship(back_populates="game", cascade="all, delete-orphan")


class Blunder(Base):
    """A single blunder: the user's move dropped the win probability sharply."""

    __tablename__ = "blunders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("analyzed_games.id"), index=True)
    ply: Mapped[int] = mapped_column(Integer)  # 1-based half-move index of the blunder
    fen_before: Mapped[str] = mapped_column(Text)  # position the user faced
    move_played_uci: Mapped[str] = mapped_column(String(8))
    move_played_san: Mapped[str] = mapped_column(String(12))
    best_move_uci: Mapped[str] = mapped_column(String(8))
    best_move_san: Mapped[str] = mapped_column(String(12))
    # Engine's punishing reply to the played blunder ("why it was a blunder");
    # null when the blunder ended the game (e.g. stalemate) or for rows
    # analyzed before this column existed.
    refutation_uci: Mapped[str | None] = mapped_column(String(8), nullable=True)
    refutation_san: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # JSON list of up to REFUTATION_LINE_PLIES {move_uci, move_san, eval_cp}
    # dicts, continuing the PV from refutation_uci onward. Null when
    # refutation_uci is null, or for rows analyzed before this column existed.
    refutation_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Same shape, the other branch: what best play looks like instead,
    # starting with the opponent's reply to best_move. This is what answers
    # "why was that the best move?" after a card is solved. Null when the
    # best move ended the game, or for rows analyzed before this column.
    best_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    eval_before_cp: Mapped[int] = mapped_column(Integer)  # from the user's perspective
    eval_after_cp: Mapped[int] = mapped_column(Integer)
    win_prob_drop: Mapped[float] = mapped_column(Float)  # 0..100 percentage points
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    game: Mapped[AnalyzedGame] = relationship(back_populates="blunders")
    # Two cards: "avoid" (play the blunderer, find the best move) and
    # "punish" (play the opponent, find the refutation) — punish is absent
    # when refutation_uci is null (the blunder ended the game).
    cards: Mapped[list["ReviewCard"]] = relationship(back_populates="blunder", cascade="all, delete-orphan")


class Tactic(Base):
    """
    A tactical moment on one of the user's moves (specs/features/03-tactics, D1).
    `outcome`: "missed" (a winning tactic was there), "allowed" (the move let the
    opponent have one) or "found" (the user played it; no cards). JSON columns
    hold text: `line` the solution (D3), `avoid_moves` UCIs accepted for the
    "avoid" card (allowed only), `themes` theme keys ([] = no clear theme).
    """

    __tablename__ = "tactics"
    __table_args__ = (UniqueConstraint("game_id", "ply", "outcome"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("analyzed_games.id"), index=True)
    ply: Mapped[int] = mapped_column(Integer)  # the user's move, 1-based like Blunder.ply
    outcome: Mapped[str] = mapped_column(String(10))  # "missed" | "allowed" | "found"
    fen_before: Mapped[str] = mapped_column(Text)  # position the user faced
    played_uci: Mapped[str] = mapped_column(String(8))
    played_san: Mapped[str] = mapped_column(String(12))
    best_uci: Mapped[str] = mapped_column(String(8))
    best_san: Mapped[str] = mapped_column(String(12))
    eval_best_cp: Mapped[int] = mapped_column(Integer)  # user's side, clamped +-1000 (mate +-10000)
    eval_played_cp: Mapped[int] = mapped_column(Integer)
    line: Mapped[str] = mapped_column(Text)  # JSON
    avoid_moves: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON list of UCIs
    themes: Mapped[str] = mapped_column(Text)  # JSON list of theme keys
    explanation: Mapped[str] = mapped_column(Text)
    # The Blunder this replaced (migration and de-dupe)
    blunder_id: Mapped[int | None] = mapped_column(ForeignKey("blunders.id"), nullable=True)
    detector_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Claude's explanation in two parts (specs/features/03-tactics/tactics-polish.md, E):
    # why the best move works, what was wrong with the game move. `ai_model` "refused" =
    # texts NULL until a version moves; shown only while `ai_detector_version` matches.
    ai_best_move: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_your_move: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_model: Mapped[str | None] = mapped_column(String(50), nullable=True)
    ai_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ai_detector_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # When the user was first shown the teaching card (specs/features/03-tactics/teach-first.md):
    # counts the item as started that day; its cards are introduced, with no ReviewLog.
    taught_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    cards: Mapped[list["ReviewCard"]] = relationship(
        back_populates="tactic", cascade="all, delete-orphan"
    )


class Endgame(Base):
    """
    A missed endgame in one of the user's games (specs/features/04-endgames, D4):
    the user's move that let the expected result go (win -> draw or loss, draw ->
    loss) when the game also ended worse. At most one per game. Evals are the
    user's side, clamped like tactics; null when only the tablebase spoke.
    """

    __tablename__ = "endgames"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("analyzed_games.id"), unique=True)
    ply: Mapped[int] = mapped_column(Integer)  # the user's mistake, 1-based like Tactic.ply
    fen_start: Mapped[str] = mapped_column(Text)  # position before the mistake, user to move
    target: Mapped[str] = mapped_column(String(4))  # "win" | "draw"
    actual: Mapped[str] = mapped_column(String(4))  # "draw" | "loss": the game's result
    played_uci: Mapped[str] = mapped_column(String(8))
    played_san: Mapped[str] = mapped_column(String(12))
    best_uci: Mapped[str] = mapped_column(String(8))
    best_san: Mapped[str] = mapped_column(String(12))
    line: Mapped[str] = mapped_column(Text)  # JSON list of UCIs after best_uci
    eval_before_cp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    eval_after_cp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tb_before: Mapped[str | None] = mapped_column(String(20), nullable=True)
    tb_after: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ending_type: Mapped[str] = mapped_column(String(12))  # endgame_outcome.ending_type key
    # JSON {what_went_wrong, the_idea}, null until written
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation_model: Mapped[str | None] = mapped_column(String(50), nullable=True)
    explanation_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detector_version: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    # One "endgame" card (F2, D10), none when a themed tactic drills the same move (R6.1).
    # Load it eagerly before deleting the row (async sessions can't lazy-load the cascade).
    cards: Mapped[list["ReviewCard"]] = relationship(
        back_populates="endgame", cascade="all, delete-orphan"
    )


class ReviewCard(Base):
    """
    FSRS spaced-repetition state for one move of one training item
    (specs/features/fsrs/fsrs.md). `stability`, `difficulty`, `fsrs_state`
    and `fsrs_step` are FSRS's own (NULL until FSRS first schedules the
    card); the SM-2 columns (`ease`, `interval_days`, `repetitions`,
    `lapses`) are still filled for the readers that use them.

    A card trains one item of a given `kind` and points to it through that
    kind's own nullable foreign-key column (only `blunder_id` so far; later
    kinds add their own column). Exactly one source column is set, matching
    `kind` — enforced by new_review_card(), not a CHECK constraint, since
    SQLite can't change a CHECK without rebuilding the table.

    `step` is which move of the item's line the card drills, so a line is
    scheduled move by move. Blunder cards are a single move: always step 0.
    """

    __tablename__ = "review_cards"
    __table_args__ = (
        UniqueConstraint("blunder_id", "card_type", "step"),
        # Later kinds' keys are named indexes, not inline constraints, so the
        # ADD COLUMN migration in db.create_tables() creates exactly what
        # create_all does on a fresh database.
        Index(
            "ux_review_cards_repertoire_move", "repertoire_move_id", "card_type", "step",
            unique=True,
        ),
        Index(
            "ux_review_cards_repertoire_deviation", "repertoire_deviation_id", "card_type", "step",
            unique=True,
        ),
        Index("ux_review_cards_tactic", "tactic_id", "card_type", "step", unique=True),
        Index("ux_review_cards_endgame", "endgame_id", "card_type", "step", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    # Server defaults on the new columns keep raw-SQL inserts that predate
    # them (and the migration's own copy) valid.
    kind: Mapped[str] = mapped_column(String(20), default="blunder", server_default="blunder")
    blunder_id: Mapped[int | None] = mapped_column(ForeignKey("blunders.id"), nullable=True)
    card_type: Mapped[str] = mapped_column(String(20))  # blunder: "avoid" | "punish"
    step: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ease: Mapped[float] = mapped_column(Float, default=2.5)
    interval_days: Mapped[float] = mapped_column(Float, default=0.0)
    repetitions: Mapped[int] = mapped_column(Integer, default=0)
    lapses: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, server_default=func.current_timestamp()
    )
    # Phase 2 source columns, one per kind (see CARD_SOURCE_COLUMNS)
    repertoire_move_id: Mapped[int | None] = mapped_column(
        ForeignKey("repertoire_moves.id"), nullable=True
    )
    repertoire_deviation_id: Mapped[int | None] = mapped_column(
        ForeignKey("repertoire_deviations.id"), nullable=True
    )
    # Phase 3: a tactic (find / spot / avoid cards, one per step)
    tactic_id: Mapped[int | None] = mapped_column(ForeignKey("tactics.id"), nullable=True)
    # FSRS state (specs/features/fsrs/fsrs.md); NULL = never scheduled by FSRS.
    # Last, in the order db.create_tables() adds them to older databases.
    stability: Mapped[float | None] = mapped_column(Float, nullable=True)
    difficulty: Mapped[float | None] = mapped_column(Float, nullable=True)
    fsrs_state: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fsrs_step: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Phase 4 F2: a missed endgame (one "convert" or "hold" card, step 0)
    endgame_id: Mapped[int | None] = mapped_column(ForeignKey("endgames.id"), nullable=True)

    blunder: Mapped[Blunder | None] = relationship(back_populates="cards")
    tactic: Mapped["Tactic | None"] = relationship(back_populates="cards")
    endgame: Mapped["Endgame | None"] = relationship(back_populates="cards")
    repertoire_move: Mapped["RepertoireMove | None"] = relationship(back_populates="cards")
    repertoire_deviation: Mapped["RepertoireDeviation | None"] = relationship(
        back_populates="cards"
    )

    @property
    def item_key(self) -> tuple[str, int]:
        """(kind, source id): the training item this card belongs to."""
        return (self.kind, self.source_id)

    @property
    def source_id(self) -> int:
        """Id in this card's kind's source table."""
        column = CARD_SOURCE_COLUMNS.get(self.kind)
        if column is None:
            raise ValueError(f"Unknown card kind: {self.kind!r}")
        return getattr(self, column)


# Card kind -> the ReviewCard column that points at its source row. A new
# kind adds its column to ReviewCard (plus its unique index and an ADD
# COLUMN migration in db.create_tables) and an entry here.
CARD_SOURCE_COLUMNS: dict[str, str] = {
    "blunder": "blunder_id",
    "opening": "repertoire_move_id",          # Phase 2: a position in the user's repertoire
    "deviation": "repertoire_deviation_id",   # Phase 2: punish an opponent's slip out of it
    "tactic": "tactic_id",                    # Phase 3: a tactic found, missed or allowed in a game
    "endgame": "endgame_id",                  # Phase 4: a missed endgame, played out
}


def new_review_card(
    *, user_id: int, kind: str, card_type: str, step: int = 0, **source: int
) -> ReviewCard:
    """
    Build a ReviewCard, checking that exactly one source is set and that it
    is the one matching `kind`, e.g. new_review_card(user_id=1, kind="blunder",
    card_type="avoid", blunder_id=7).
    """
    if kind not in CARD_SOURCE_COLUMNS:
        raise ValueError(f"Unknown card kind: {kind!r}")
    given = {col for col, value in source.items() if value is not None}
    unknown = set(source) - set(CARD_SOURCE_COLUMNS.values())
    if unknown:
        raise ValueError(f"Not a card source column: {sorted(unknown)}")
    if given != {CARD_SOURCE_COLUMNS[kind]}:
        raise ValueError(
            f"A {kind!r} card needs exactly {CARD_SOURCE_COLUMNS[kind]!r} set, got {sorted(given)}"
        )
    return ReviewCard(user_id=user_id, kind=kind, card_type=card_type, step=step, **source)


class ReviewLog(Base):
    """Raw review history — the substrate for future progress tracking."""

    __tablename__ = "review_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    card_id: Mapped[int] = mapped_column(ForeignKey("review_cards.id"), index=True)
    grade: Mapped[str] = mapped_column(String(8))  # "again" (wrong) | "good" (right); older rows may say "easy"
    reviewed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TrainingRun(Base):
    """One training item played to its end: a tactic line or an opening
    variation (daily-rings.md). Append-only, like ReviewLog; the rings count
    today's rows. run_id is the client's id for the run, so a retried post
    isn't counted twice."""

    __tablename__ = "training_runs"
    __table_args__ = (UniqueConstraint("user_id", "run_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    area: Mapped[str] = mapped_column(String(16))  # one of RING_AREAS
    ref: Mapped[str] = mapped_column(String(64))  # tactic id or course id
    run_id: Mapped[str] = mapped_column(String(64))
    finished_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# --- Phase 3 F3: Woodpecker drills (specs/features/03-tactics/woodpecker.md) --


class WoodpeckerSet(Base):
    """A fixed set of positions from the user's games, solved cycle after cycle.
    At most one "active" set per user (partial unique index made in
    create_tables())."""

    __tablename__ = "woodpecker_sets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    source: Mapped[str] = mapped_column(String(10))  # "month" | "recent"
    source_month: Mapped[str | None] = mapped_column(String(7), nullable=True)  # "2026-11"
    size: Mapped[int] = mapped_column(Integer)  # the size asked for: 25 / 50 / 100
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | done | stopped
    cycle: Mapped[int] = mapped_column(Integer, default=1)  # current cycle, 1-based
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class WoodpeckerItem(Base):
    """One position of a set. One source column per kind, like ReviewCard
    (tactics only for now). `skip`: the line can't be replayed, so the item is
    left out of every cycle."""

    __tablename__ = "woodpecker_set_items"
    __table_args__ = (UniqueConstraint("set_id", "tactic_id", "card_type"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("woodpecker_sets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="tactic")
    tactic_id: Mapped[int | None] = mapped_column(ForeignKey("tactics.id"), nullable=True)
    card_type: Mapped[str] = mapped_column(String(10))  # "find" | "spot"
    position: Mapped[int] = mapped_column(Integer)  # 0-based order of creation
    skip: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")


class WoodpeckerAttempt(Base):
    """One solve of one position in one cycle. Append-only, never in ReviewLog;
    the first attempt recorded for (item, cycle) wins."""

    __tablename__ = "woodpecker_attempts"
    __table_args__ = (UniqueConstraint("item_id", "cycle"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    set_id: Mapped[int] = mapped_column(ForeignKey("woodpecker_sets.id"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("woodpecker_set_items.id"))
    cycle: Mapped[int] = mapped_column(Integer)
    correct: Mapped[bool] = mapped_column(Boolean)  # right first time
    seconds: Mapped[float] = mapped_column(Float)  # solving time, 0 < s <= 600
    attempted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# --- Phase 2: openings (specs/features/02-openings, design D2) -------------
#
# Positions are keyed by python-chess's board.epd(): the first four FEN
# fields (placement, side to move, castling, en passant only when a capture
# is legal), so transpositions share a key.


class RepertoireMove(Base):
    """The user's chosen move in a position where it's their turn."""

    __tablename__ = "repertoire_moves"
    __table_args__ = (UniqueConstraint("user_id", "color", "position_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    color: Mapped[str] = mapped_column(String(5))  # the repertoire: "white" | "black"
    position_key: Mapped[str] = mapped_column(String(100))  # board.epd() before the move
    move_uci: Mapped[str] = mapped_column(String(8))
    move_san: Mapped[str] = mapped_column(String(12))
    # The user's previous repertoire position in the line this was accepted
    # from; NULL at the root. Gives line order and the line shown in review.
    parent_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # "games" (accepted suggestion) | "manual" (the old builder) | "course"
    source: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # The course that taught it. Only these moves are trained
    # (course-openings.md); the others stay in the table, hidden.
    course_id: Mapped[int | None] = mapped_column(
        ForeignKey("opening_courses.id"), nullable=True, index=True
    )

    cards: Mapped[list[ReviewCard]] = relationship(
        back_populates="repertoire_move", cascade="all, delete-orphan"
    )


# The repertoire moves that are trained: the ones a course taught
# (course-openings.md). Every reader of the repertoire filters with this.
TRAINED = RepertoireMove.course_id.is_not(None)


class OpeningCourse(Base):
    """An opening the user is learning as a course (specs/features/02-openings/opening-course.md)."""

    __tablename__ = "opening_courses"
    __table_args__ = (UniqueConstraint("user_id", "color", "spine_uci"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    color: Mapped[str] = mapped_column(String(5))  # "white" | "black"
    name: Mapped[str] = mapped_column(String(200))
    eco: Mapped[str] = mapped_column(String(3))
    spine_uci: Mapped[str] = mapped_column(String(400))  # the named line's moves, space separated
    entry_ply: Mapped[int] = mapped_column(Integer)
    depth: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # Null until every variation at the current depth is learned; cleared on "go deeper"
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Two clean runs before the next variation: None = no drill; "" = the
    # current variation has a new move, its end not reached yet; else the
    # variation being drilled (uci, space separated)
    drill_uci: Mapped[str | None] = mapped_column(String(400), nullable=True)
    drill_clean: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # The whole course's variation count, from the explanations job's last walk
    # (course-variations.md D1); planned_complete = 1 once that walk was whole
    planned_variations: Mapped[int | None] = mapped_column(Integer, nullable=True)
    planned_complete: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class OpeningExplanation(Base):
    """Why a move makes sense in a position. Shared across users."""

    __tablename__ = "opening_explanations"
    __table_args__ = (UniqueConstraint("position_key", "move_uci", "source"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_key: Mapped[str] = mapped_column(String(100), index=True)
    move_uci: Mapped[str] = mapped_column(String(8))
    source: Mapped[str] = mapped_column(String(10))  # "claude" | "owner"; owner wins
    body: Mapped[str] = mapped_column(Text)  # JSON v2: {their_move|null, why_this_move, plan}; v1: {plan, why_this_move, pawn_structure|null}
    model: Mapped[str | None] = mapped_column(String(40), nullable=True)  # NULL for owner-written
    prompt_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    report_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ExplanationReport(Base):
    """A user flagging an explanation as wrong; one per user per explanation."""

    __tablename__ = "explanation_reports"
    __table_args__ = (UniqueConstraint("explanation_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    explanation_id: Mapped[int] = mapped_column(ForeignKey("opening_explanations.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RepertoireDeviation(Base):
    """The first point where a game left the user's repertoire (one per game)."""

    __tablename__ = "repertoire_deviations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("analyzed_games.id"), unique=True)
    ply: Mapped[int] = mapped_column(Integer)
    side: Mapped[str] = mapped_column(String(8))  # "user" | "opponent"
    position_key: Mapped[str] = mapped_column(String(100))
    expected_uci: Mapped[str | None] = mapped_column(String(8), nullable=True)
    played_uci: Mapped[str] = mapped_column(String(8))
    # Engine's best reply when the opponent's deviation was a blunder (R6.3)
    punish_uci: Mapped[str | None] = mapped_column(String(8), nullable=True)
    played_was_theory: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    cards: Mapped[list[ReviewCard]] = relationship(
        back_populates="repertoire_deviation", cascade="all, delete-orphan"
    )


class OpeningName(Base):
    """Named opening positions from the lichess-org/chess-openings dataset (CC0)."""

    __tablename__ = "opening_names"

    position_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    eco: Mapped[str] = mapped_column(String(3))
    name: Mapped[str] = mapped_column(String(200))


class TheoryMove(Base):
    """A move on one of the dataset's named lines: 'theory' (R2.5)."""

    __tablename__ = "theory_moves"

    position_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    move_uci: Mapped[str] = mapped_column(String(8), primary_key=True)
    line_name: Mapped[str] = mapped_column(String(200))  # the shortest named line it's on


class ExplanationBatch(Base):
    """A Message Batch of explanations in flight, so a restart resumes it (D4)."""

    __tablename__ = "explanation_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_id: Mapped[str] = mapped_column(String(100), unique=True)
    model: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    prompt_version: Mapped[int | None] = mapped_column(Integer, nullable=True)  # null: before v4
    # "opening" | "endgame" (specs/features/04-endgames, D7): each cycle reads only its own
    kind: Mapped[str] = mapped_column(String(10), default="opening", server_default="opening")


class ExplanationRequest(Base):
    """A move a course will teach, queued for the batch explanation worker
    before it is in anyone's repertoire (opening-course.md, "Explanations for
    the whole course"). Settled once any explanation (or marker) exists."""

    __tablename__ = "explanation_requests"
    __table_args__ = (UniqueConstraint("position_key", "move_uci"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_key: Mapped[str] = mapped_column(String(100))
    move_uci: Mapped[str] = mapped_column(String(8))
    move_san: Mapped[str] = mapped_column(String(12))
    color: Mapped[str] = mapped_column(String(5))  # the side playing the move
    line_uci: Mapped[str] = mapped_column(String(400))  # the moves before it, space separated
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ExplorerCache(Base):
    """Optional Lichess opening explorer results, per position and rating band (D8)."""

    __tablename__ = "explorer_cache"

    position_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    rating_band: Mapped[str] = mapped_column(String(20), primary_key=True)
    body: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EngineLine(Base):
    """Stockfish's ranked moves for a position (repertoire graph), shared across
    users and kept: an engine upgrade isn't a reason to recompute."""

    __tablename__ = "engine_lines"

    position_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    depth: Mapped[int] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)  # JSON: [[uci, san, eval_cp], ...], best first
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class TablebaseCache(Base):
    """Lichess tablebase answers (endgames, D5), kept forever: a tablebase
    result never changes. Key: the FEN without its move counters."""

    __tablename__ = "tablebase_cache"

    fen: Mapped[str] = mapped_column(String(100), primary_key=True)
    body: Mapped[str] = mapped_column(Text)  # the raw JSON response
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppMeta(Base):
    """Small key-value facts about the app's own data, e.g. which version of
    the opening dataset is loaded (opening_book)."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
