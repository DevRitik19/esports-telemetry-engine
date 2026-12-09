import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.tournament import Team, Tournament


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Lobby(Base):
    """Individual Battle Royale or Solo FFA lobby match within a tournament."""

    __tablename__ = "lobbies"
    __table_args__ = (
        UniqueConstraint(
            "tournament_id",
            "lobby_number",
            name="uq_lobbies_tournament_number",
        ),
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
    lobby_number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    map_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        server_default=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    tournament: Mapped["Tournament"] = relationship(
        "Tournament",
        back_populates="lobbies",
    )
    results: Mapped[list["LobbyStanding"]] = relationship(
        "LobbyStanding",
        back_populates="lobby",
        cascade="all, delete-orphan",
        order_by="LobbyStanding.placement",
    )


class LobbyStanding(Base):
    """Per-lobby placement and points record for Battle Royale / FFA participants."""

    __tablename__ = "lobby_standings"
    __table_args__ = (
        UniqueConstraint("lobby_id", "team_id", name="uq_lobby_standings_lobby_team"),
        UniqueConstraint("lobby_id", "placement", name="uq_lobby_standings_lobby_placement"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    lobby_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("lobbies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tournament_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tournaments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    team_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("teams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    placement: Mapped[int] = mapped_column(Integer, nullable=False)
    kills: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    placement_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    kill_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    wins: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utc_now,
        server_default=func.now(),
        nullable=False,
    )

    lobby: Mapped["Lobby"] = relationship("Lobby", back_populates="results")
    team: Mapped["Team"] = relationship("Team")
