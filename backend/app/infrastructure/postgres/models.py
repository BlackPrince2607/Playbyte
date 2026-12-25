from datetime import date, datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, ENUM, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _pg_enum(*values: str, name: str) -> ENUM:
    """Use existing Postgres ENUM types from migrations (do not CREATE TYPE)."""
    return ENUM(*values, name=name, create_type=False)


user_status = _pg_enum("active", "disabled", "deleted", name="user_status")
actor_visibility = _pg_enum("public", "friends", "private", name="actor_visibility")
moment_type = _pg_enum("predict", "pulse", "reaction", name="moment_type")
moment_status = _pg_enum(
    "draft", "scheduled", "ready", "live", "closed", "retired", name="moment_status"
)
restricted_topic = _pg_enum("none", "health", "tragedy", "election", name="restricted_topic")
friendship_status = _pg_enum("pending", "accepted", "blocked", name="friendship_status")
challenge_status = _pg_enum(
    "pending", "active", "completed", "declined", "expired", name="challenge_status"
)
matchmaking_ticket_status = _pg_enum(
    "searching", "matched", "cancelled", "expired", name="matchmaking_ticket_status"
)
match_status = _pg_enum(
    "ready", "playing", "completed", "cancelled", "forfeit", "expired", name="match_status"
)
game_status = _pg_enum("enabled", "disabled", name="game_status")
window_status = _pg_enum("draft", "active", "ended", name="window_status")
outbox_status = _pg_enum("pending", "processing", "done", "dead", name="outbox_status")
report_status = _pg_enum("open", "reviewed", "actioned", "dismissed", name="report_status")
data_request_type = _pg_enum("export", "deletion", name="data_request_type")
data_request_status = _pg_enum(
    "queued", "processing", "complete", "failed", name="data_request_status"
)
approval_decision = _pg_enum("approve", "reject", name="approval_decision")
volume_state = _pg_enum("nascent", "building", "mature", name="volume_state")
scoring_mode = _pg_enum("none", "correct_option", name="scoring_mode")


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    auth_subject: Mapped[str | None] = mapped_column(Text, unique=True)
    status: Mapped[str] = mapped_column(user_status, default="active")
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    age_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_bot: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    profile: Mapped["Profile"] = relationship(back_populates="user", uselist=False)


class GuestSession(Base):
    __tablename__ = "guest_sessions"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    moments_responded_count: Mapped[int] = mapped_column(Integer, default=0)
    games_played_count: Mapped[int] = mapped_column(Integer, default=0)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    converted_user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Profile(Base):
    __tablename__ = "profiles"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    display_name: Mapped[str] = mapped_column(Text, default="Player")
    avatar_key: Mapped[str | None] = mapped_column(Text)
    bio: Mapped[str | None] = mapped_column(Text)
    default_visibility: Mapped[str] = mapped_column(actor_visibility, default="friends")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    user: Mapped[User] = relationship(back_populates="profile")


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))


class ContentTag(Base):
    __tablename__ = "content_tags"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    slug: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class MomentTag(Base):
    __tablename__ = "moment_tags"

    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"), primary_key=True)
    tag_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("content_tags.id"), primary_key=True)


class UserInterest(Base):
    __tablename__ = "user_interests"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    category_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("categories.id"), primary_key=True)


class GuestInterest(Base):
    __tablename__ = "guest_interests"

    guest_session_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id"), primary_key=True
    )
    category_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("categories.id"), primary_key=True)


class ContentWindow(Base):
    __tablename__ = "content_windows"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    slug: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text)
    category_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("categories.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(window_status, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Moment(Base):
    __tablename__ = "moments"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    type: Mapped[str] = mapped_column(moment_type)
    category_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("categories.id"))
    content_window_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("content_windows.id"))
    status: Mapped[str] = mapped_column(moment_status, default="draft")
    restricted_topic: Mapped[str] = mapped_column(restricted_topic, default="none")
    prompt: Mapped[str] = mapped_column(Text)
    prompt_hi: Mapped[str | None] = mapped_column(Text)
    content_lang: Mapped[str] = mapped_column(Text, default="en")
    prompt_image_key: Mapped[str | None] = mapped_column(Text)
    prompt_video_url: Mapped[str | None] = mapped_column(Text)
    scoring_mode: Mapped[str] = mapped_column(scoring_mode, default="none")
    content_format: Mapped[str | None] = mapped_column(Text)
    content_type: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    topic_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("content_topics.id", ondelete="SET NULL"))
    content_concept_id: Mapped[str | None] = mapped_column(Text)
    generation_batch_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("generation_runs.id", ondelete="SET NULL")
    )
    source_reference: Mapped[str | None] = mapped_column(Text)
    quality_score: Mapped[float | None] = mapped_column(Float)
    quality_details: Mapped[dict | None] = mapped_column(JSONB)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content_class: Mapped[str | None] = mapped_column(Text)

    options: Mapped[list["MomentOption"]] = relationship(back_populates="moment")
    category: Mapped[Category] = relationship()


class MomentOption(Base):
    __tablename__ = "moment_options"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"))
    label: Mapped[str | None] = mapped_column(Text)
    label_hi: Mapped[str | None] = mapped_column(Text)
    image_key: Mapped[str | None] = mapped_column(Text)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer)
    moment: Mapped[Moment] = relationship(back_populates="options")


class Response(Base):
    __tablename__ = "responses"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"))
    option_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moment_options.id"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    guest_session_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("guest_sessions.id"))
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CrowdSnapshot(Base):
    __tablename__ = "crowd_snapshots"

    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=0)
    total_responses: Mapped[int] = mapped_column(Integer, default=0)
    option_counts: Mapped[dict] = mapped_column(JSONB, default=dict)
    joined_last_minute: Mapped[int] = mapped_column(Integer, default=0)
    volume_state: Mapped[str] = mapped_column(volume_state, default="nascent")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Friendship(Base):
    __tablename__ = "friendships"
    __table_args__ = (UniqueConstraint("user_a", "user_b"), CheckConstraint("user_a < user_b"))

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_a: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    user_b: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(friendship_status, default="pending")
    requested_by: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Challenge(Base):
    __tablename__ = "challenges"
    __table_args__ = (CheckConstraint("challenger_id <> opponent_id"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    challenger_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    opponent_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    game_key: Mapped[str] = mapped_column(Text, ForeignKey("mini_games.key"))
    moment_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"))
    seed: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(challenge_status, default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    challenger_play_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("game_plays.id"))
    opponent_play_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("game_plays.id"))
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MatchmakingTicket(Base):
    __tablename__ = "matchmaking_tickets"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    game_key: Mapped[str | None] = mapped_column(Text, ForeignKey("mini_games.key"))
    category: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(matchmaking_ticket_status, default="searching")
    region: Mapped[str | None] = mapped_column(Text)
    skill_bucket: Mapped[int | None] = mapped_column(Integer)
    preferred_opponent_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    match_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("matches.id"))
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    last_heartbeat_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (CheckConstraint("player_a_id <> player_b_id"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    game_key: Mapped[str] = mapped_column(Text, ForeignKey("mini_games.key"))
    seed: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(match_status, default="ready")
    player_a_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    player_b_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    play_a_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("game_plays.id"))
    play_b_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("game_plays.id"))
    ticket_a_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("matchmaking_tickets.id"))
    ticket_b_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("matchmaking_tickets.id"))
    found_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    play_deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rematch_of_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("matches.id"))
    opponent_is_bot: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MatchEvent(Base):
    __tablename__ = "match_events"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    match_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("matches.id"))
    kind: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ResponseVisibility(Base):
    __tablename__ = "response_visibility"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"), primary_key=True)
    visibility: Mapped[str] = mapped_column(actor_visibility)


class MomentApproval(Base):
    __tablename__ = "moment_approvals"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"))
    approver_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    decision: Mapped[str] = mapped_column(approval_decision)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MiniGame(Base):
    __tablename__ = "mini_games"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    blurb: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(game_status, default="enabled")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[dict] = mapped_column(JSONB, default=dict)
    engine: Mapped[str | None] = mapped_column(Text)
    variation: Mapped[str | None] = mapped_column(Text)
    config_version: Mapped[int] = mapped_column(Integer, default=1)
    score_direction: Mapped[str] = mapped_column(Text, default="higher_is_better")


class GamePlay(Base):
    __tablename__ = "game_plays"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    game_key: Mapped[str] = mapped_column(Text, ForeignKey("mini_games.key"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    guest_session_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("guest_sessions.id"))
    score: Mapped[int] = mapped_column(Integer)
    duration_ms: Mapped[int] = mapped_column(Integer)
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    engine: Mapped[str | None] = mapped_column(Text)
    variation: Mapped[str | None] = mapped_column(Text)
    seed: Mapped[str | None] = mapped_column(Text)
    engine_version: Mapped[int | None] = mapped_column(Integer)
    config_version: Mapped[int | None] = mapped_column(Integer)
    summary: Mapped[dict | None] = mapped_column(JSONB)
    challenge_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("challenges.id"))
    match_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("matches.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ContentItem(Base):
    __tablename__ = "content_items"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str] = mapped_column(Text)
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    locale: Mapped[str] = mapped_column(Text, default="en-IN")
    categories: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    tags: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    difficulty: Mapped[float] = mapped_column(Float, default=0.5)
    popularity: Mapped[float] = mapped_column(Float, default=0.5)
    answer: Mapped[str | None] = mapped_column(Text)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict)
    media: Mapped[list] = mapped_column(JSONB, default=list)
    facts: Mapped[list] = mapped_column(JSONB, default=list)
    hints: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    distractor_group: Mapped[str | None] = mapped_column(Text)
    source: Mapped[dict | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, default="draft")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    content_concept_id: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ContentPack(Base):
    __tablename__ = "content_packs"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    types: Mapped[list[str]] = mapped_column(ARRAY(Text))
    categories: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    locale: Mapped[str | None] = mapped_column(Text)
    max_items: Mapped[int] = mapped_column(Integer, default=500)
    status: Mapped[str] = mapped_column(Text, default="enabled")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GameEvent(Base):
    __tablename__ = "game_events"
    __table_args__ = (
        Index(
            "game_events_session_client_event_uidx",
            "session_id",
            "client_event_id",
            unique=True,
            postgresql_where=text("client_event_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    type: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    session_id: Mapped[str] = mapped_column(Text)
    game_key: Mapped[str] = mapped_column(Text)
    engine: Mapped[str | None] = mapped_column(Text)
    engine_version: Mapped[int | None] = mapped_column(Integer)
    variation: Mapped[str | None] = mapped_column(Text)
    round: Mapped[int | None] = mapped_column(Integer)
    seed: Mapped[str | None] = mapped_column(Text)
    clock_ms: Mapped[int | None] = mapped_column(Integer)
    props: Mapped[dict | None] = mapped_column(JSONB)
    client_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    app_version: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    guest_session_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("guest_sessions.id"))
    client_event_id: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChoiceVote(Base):
    """One preference vote per game session and Choice pair; the source of truth for crowd tallies."""

    __tablename__ = "choice_votes"
    __table_args__ = (CheckConstraint("vote IN ('a', 'b')", name="choice_votes_vote_check"),)

    item_id: Mapped[str] = mapped_column(Text, ForeignKey("content_items.id", ondelete="CASCADE"), primary_key=True)
    session_id: Mapped[str] = mapped_column(Text, primary_key=True)
    vote: Mapped[str] = mapped_column(Text)
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))
    guest_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _one_actor_args(table: str) -> tuple:
    return (
        CheckConstraint("(user_id IS NULL) <> (guest_session_id IS NULL)", name=f"{table}_one_actor"),
        Index(f"{table}_user_uidx", "moment_id", "user_id", unique=True, postgresql_where=text("user_id IS NOT NULL")),
        Index(
            f"{table}_guest_uidx",
            "moment_id",
            "guest_session_id",
            unique=True,
            postgresql_where=text("guest_session_id IS NOT NULL"),
        ),
    )


class MomentLike(Base):
    __tablename__ = "moment_likes"
    __table_args__ = _one_actor_args("moment_likes")

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id", ondelete="CASCADE"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    guest_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MomentShare(Base):
    __tablename__ = "moment_shares"
    __table_args__ = _one_actor_args("moment_shares")

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id", ondelete="CASCADE"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    guest_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id", ondelete="CASCADE")
    )
    channel: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MomentView(Base):
    __tablename__ = "moment_views"
    __table_args__ = _one_actor_args("moment_views")

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id", ondelete="CASCADE"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    guest_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id", ondelete="CASCADE")
    )
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    interaction_status: Mapped[str] = mapped_column(Text, default="SEEN")
    first_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    skipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    impression_count: Mapped[int] = mapped_column(Integer, default=1)


class MomentComment(Base):
    __tablename__ = "moment_comments"
    __table_args__ = (
        CheckConstraint("char_length(body) BETWEEN 1 AND 280", name="moment_comments_body_len"),
        CheckConstraint("status IN ('visible', 'hidden', 'deleted')", name="moment_comments_status_check"),
        Index(
            "moment_comments_moment_idx",
            "moment_id",
            text("created_at DESC"),
            text("id DESC"),
            postgresql_where=text("status = 'visible'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="visible", server_default="visible")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _game_actor_args(table: str) -> tuple:
    return (
        CheckConstraint("(user_id IS NULL) <> (guest_session_id IS NULL)", name=f"{table}_one_actor"),
        Index(f"{table}_user_uidx", "game_key", "user_id", unique=True, postgresql_where=text("user_id IS NOT NULL")),
        Index(
            f"{table}_guest_uidx",
            "game_key",
            "guest_session_id",
            unique=True,
            postgresql_where=text("guest_session_id IS NOT NULL"),
        ),
    )


class GameLike(Base):
    __tablename__ = "game_likes"
    __table_args__ = _game_actor_args("game_likes")

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    game_key: Mapped[str] = mapped_column(Text, ForeignKey("mini_games.key", ondelete="CASCADE"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    guest_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GameShare(Base):
    __tablename__ = "game_shares"
    __table_args__ = _game_actor_args("game_shares")

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    game_key: Mapped[str] = mapped_column(Text, ForeignKey("mini_games.key", ondelete="CASCADE"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    guest_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id", ondelete="CASCADE")
    )
    channel: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GameComment(Base):
    __tablename__ = "game_comments"
    __table_args__ = (
        CheckConstraint("char_length(body) BETWEEN 1 AND 280", name="game_comments_body_len"),
        CheckConstraint("status IN ('visible', 'hidden', 'deleted')", name="game_comments_status_check"),
        Index(
            "game_comments_game_idx",
            "game_key",
            text("created_at DESC"),
            text("id DESC"),
            postgresql_where=text("status = 'visible'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    game_key: Mapped[str] = mapped_column(Text, ForeignKey("mini_games.key", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, default="visible", server_default="visible")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShareCard(Base):
    __tablename__ = "share_cards"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    moment_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("moments.id"))
    game_key: Mapped[str | None] = mapped_column(Text, ForeignKey("mini_games.key"))
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    guest_session_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("guest_sessions.id"))
    asset_key: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    reporter_user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    reporter_guest_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("guest_sessions.id"))
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(report_status, default="open")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OutboxEvent(Base):
    __tablename__ = "outbox_events"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    type: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(outbox_status, default="pending")
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PushToken(Base):
    __tablename__ = "push_tokens"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    platform: Mapped[str] = mapped_column(Text)
    token: Mapped[str] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    live_now: Mapped[bool] = mapped_column(Boolean, default=True)
    trending: Mapped[bool] = mapped_column(Boolean, default=True)
    friend_activity: Mapped[bool] = mapped_column(Boolean, default=True)


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (UniqueConstraint("user_id", "event_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    event_key: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserDailyStat(Base):
    __tablename__ = "user_daily_stats"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    date: Mapped[date] = mapped_column(Date, primary_key=True)
    moments_joined: Mapped[int] = mapped_column(Integer, default=0)
    games_played: Mapped[int] = mapped_column(Integer, default=0)
    majority_matches: Mapped[int] = mapped_column(Integer, default=0)
    unique_people: Mapped[int] = mapped_column(Integer, default=0)


class DataRequest(Base):
    __tablename__ = "data_requests"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    type: Mapped[str] = mapped_column(data_request_type)
    status: Mapped[str] = mapped_column(data_request_status, default="queued")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    download_key: Mapped[str | None] = mapped_column(Text)


class Consent(Base):
    __tablename__ = "consents"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(Text)
    granted: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AdminUser(Base):
    __tablename__ = "admin_users"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(Text, default="editor")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    actor_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True))
    action: Mapped[str] = mapped_column(Text)
    resource: Mapped[str] = mapped_column(Text)
    resource_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModerationAction(Base):
    __tablename__ = "moderation_actions"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    actor_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[str] = mapped_column(Text)
    action: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Wallet(Base):
    __tablename__ = "wallets"
    __table_args__ = (CheckConstraint("balance >= 0", name="wallets_balance_chk"),)

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    balance: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CoinLedger(Base):
    __tablename__ = "coin_ledger"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    delta: Mapped[int] = mapped_column(Integer)
    balance_after: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(Text)
    ref_type: Mapped[str | None] = mapped_column(Text)
    ref_id: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EconomyDay(Base):
    __tablename__ = "economy_days"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    free_hints_used: Mapped[int] = mapped_column(Integer, default=0)
    games_rewarded: Mapped[int] = mapped_column(Integer, default=0)
    moments_rewarded: Mapped[int] = mapped_column(Integer, default=0)
    streak_claimed: Mapped[bool] = mapped_column(Boolean, default=False)


class UserStreak(Base):
    __tablename__ = "user_streaks"

    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"), primary_key=True)
    current_count: Mapped[int] = mapped_column(Integer, default=0)
    best_count: Mapped[int] = mapped_column(Integer, default=0)
    last_active_date: Mapped[date | None] = mapped_column(Date)
    freezes: Mapped[int] = mapped_column(Integer, default=0)
    lost_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    lost_on: Mapped[date | None] = mapped_column(Date)
    milestones: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IapPurchase(Base):
    __tablename__ = "iap_purchases"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    user_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id"))
    store: Mapped[str] = mapped_column(Text)
    store_transaction_id: Mapped[str] = mapped_column(Text, unique=True)
    product_id: Mapped[str] = mapped_column(Text)
    coins: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ContentCategoryPolicy(Base):
    __tablename__ = "content_category_policies"

    category_slug: Mapped[str] = mapped_column(Text, primary_key=True)
    validity_hours: Mapped[int | None] = mapped_column(Integer)
    expiry_mode: Mapped[str] = mapped_column(Text, default="time")
    min_quality: Mapped[float] = mapped_column(Float, default=0.5)
    evergreen_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    min_inventory: Mapped[int] = mapped_column(Integer, default=6)
    target_inventory: Mapped[int] = mapped_column(Integer, default=12)
    max_inventory: Mapped[int] = mapped_column(Integer, default=24)
    generation_batch_size: Mapped[int] = mapped_column(Integer, default=4)
    category_priority: Mapped[float] = mapped_column(Float, default=1)
    cooldown_hours: Mapped[int] = mapped_column(Integer, default=4)
    freshness_hours: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GenerationRun(Base):
    __tablename__ = "generation_runs"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    status: Mapped[str] = mapped_column(Text, default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    candidates: Mapped[int] = mapped_column(Integer, default=0)
    published: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    trigger_reason: Mapped[str | None] = mapped_column(Text)
    estimated_cost_usd: Mapped[float | None] = mapped_column(Float)
    model_calls: Mapped[int] = mapped_column(Integer, default=0)


class ContentTopic(Base):
    __tablename__ = "content_topics"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    topic_key: Mapped[str] = mapped_column(Text, unique=True)
    topic_name: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(Text)
    source_type: Mapped[str] = mapped_column(Text)
    source_reference: Mapped[str | None] = mapped_column(Text)
    source_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    topic_status: Mapped[str] = mapped_column(Text, default="DISCOVERED")
    freshness_score: Mapped[float] = mapped_column(Float, default=0)
    relevance_score: Mapped[float] = mapped_column(Float, default=0)
    content_class: Mapped[str] = mapped_column(Text, default="opinion")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ContentTopicHistory(Base):
    __tablename__ = "content_topic_history"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    topic_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("content_topics.id", ondelete="CASCADE"))
    source_reference: Mapped[str | None] = mapped_column(Text)
    headline: Mapped[str] = mapped_column(Text)
    source_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GenerationRejection(Base):
    __tablename__ = "generation_rejections"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    generation_run_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("generation_runs.id", ondelete="SET NULL")
    )
    category: Mapped[str | None] = mapped_column(Text)
    language: Mapped[str | None] = mapped_column(Text)
    prompt: Mapped[str | None] = mapped_column(Text)
    stage: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    quality_score: Mapped[float | None] = mapped_column(Float)
    details: Mapped[dict | None] = mapped_column(JSONB)
    payload: Mapped[dict | None] = mapped_column(JSONB)
    review_status: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ContentItemExposure(Base):
    __tablename__ = "content_item_exposures"
    __table_args__ = (
        CheckConstraint(
            "(user_id IS NULL) <> (guest_session_id IS NULL)",
            name="content_item_exposures_one_actor",
        ),
        Index(
            "content_item_exposures_user_uidx",
            "content_item_id",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL"),
        ),
        Index(
            "content_item_exposures_guest_uidx",
            "content_item_id",
            "guest_session_id",
            unique=True,
            postgresql_where=text("guest_session_id IS NOT NULL"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))
    content_item_id: Mapped[str] = mapped_column(Text, ForeignKey("content_items.id", ondelete="CASCADE"))
    content_concept_id: Mapped[str | None] = mapped_column(Text)
    game_key: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    guest_session_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("guest_sessions.id", ondelete="CASCADE")
    )
    exposure_status: Mapped[str] = mapped_column(Text, default="SEEN")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RuntimeConfig(Base):
    __tablename__ = "runtime_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    payload: Mapped[dict] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[str | None] = mapped_column(Text)


class RuntimeConfigRevision(Base):
    __tablename__ = "runtime_config_revisions"

    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    actor_id: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
