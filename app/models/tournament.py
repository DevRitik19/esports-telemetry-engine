import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.match import Match


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Tournament(Base):
    """Esports tournament configuration, map pool, and bracket status."""

    __tablename__ = "tournaments"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    game: Mapped[str] = mapped_column(String(64), nullable=False, default="codm")
    format: Mapped[str] = mapped_column(String(32), nullable=False, default="single_elim")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="registration")
    map_pool: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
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


class Team(Base):
    """Seeded team roster registered in a tournament."""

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
