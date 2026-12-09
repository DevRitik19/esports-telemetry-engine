import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.lobby import Lobby
    from app.models.match import Match


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Tournament(Base):
    """Multi-game esports tournament configuration, rules, and bracket/lobby state."""

    __tablename__ = "tournaments"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    game: Mapped[str] = mapped_column(String(64), nullable=False, default="codm")
    game_title: Mapped[str] = mapped_column(String(64), nullable=False, default="codm")
    format: Mapped[str] = mapped_column(String(32), nullable=False, default="single_elim")
    format_type: Mapped[str] = mapped_column(String(32), nullable=False, default="head_to_head")
    veto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="registration")
    map_pool: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    rules_config: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
    )
    registration_closes_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    starts_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        server_default=func.now(),
        nullable=False,
    )

    teams: Mapped[list["Team"]] = relationship(
        "Team",
        back_populates="tournament",
        cascade="all, delete-orphan",
        order_by="Team.seed",
    )
    matches: Mapped[list["Match"]] = relationship(
        "Match",
        back_populates="tournament",
        cascade="all, delete-orphan",
        order_by="(Match.round_number, Match.match_number)",
    )
    lobbies: Mapped[list["Lobby"]] = relationship(
        "Lobby",
        back_populates="tournament",
        cascade="all, delete-orphan",
        order_by="Lobby.lobby_number",
    )


class Team(Base):
    """Seeded team, squad, or solo player registered in a tournament."""

    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("tournament_id", "seed", name="uq_teams_tournament_seed"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    tournament_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tournaments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    tag: Mapped[str] = mapped_column(String(5), nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        server_default=func.now(),
        nullable=False,
    )

    tournament: Mapped["Tournament"] = relationship(
        "Tournament",
        back_populates="teams",
    )
