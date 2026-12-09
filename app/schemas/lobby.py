from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class LobbyCreate(BaseModel):
    """Request payload for creating a Battle Royale or Solo FFA lobby."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Match 1 — Erangel",
                "lobby_number": 1,
                "map_name": "Erangel",
            }
        }
    )

    name: str | None = Field(default=None, min_length=1, max_length=120)
    lobby_number: int | None = Field(default=None, ge=1)
    map_name: str | None = Field(default=None, max_length=100)


class LobbyResultEntry(BaseModel):
    """Single squad or solo player placement and kills within a lobby."""

    team_id: UUID
    placement: int = Field(..., ge=1)
    kills: int = Field(default=0, ge=0)


class LobbyResultsSubmit(BaseModel):
    """Request payload for recording placements and kills in a lobby."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "results": [
                    {
                        "team_id": "550e8400-e29b-41d4-a716-446655440001",
                        "placement": 1,
                        "kills": 12,
                    },
                    {
                        "team_id": "550e8400-e29b-41d4-a716-446655440002",
                        "placement": 2,
                        "kills": 7,
                    },
                ]
            }
        }
    )

    results: list[LobbyResultEntry] = Field(..., min_length=1)


class LobbyStandingRead(BaseModel):
    """Computed points entry for a single lobby."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lobby_id: UUID
    tournament_id: UUID
    team_id: UUID
    team_name: str = ""
    team_tag: str = ""
    placement: int
    kills: int
    placement_points: int
    kill_points: int
    wins: int
    total_points: int
    created_at: datetime


class LobbyRead(BaseModel):
    """Lobby representation including recorded participant results."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tournament_id: UUID
    lobby_number: int
    name: str
    map_name: str | None
    status: str
    created_at: datetime
    completed_at: datetime | None
    results: list[LobbyStandingRead] = Field(default_factory=list)


class CumulativeStandingRead(BaseModel):
    """Aggregated leaderboard row across all completed lobbies in a tournament."""

    rank: int
    team_id: UUID
    team_name: str
    team_tag: str
    seed: int
    matches_played: int
    wins: int
    placement_points: int
    kills: int
    kill_points: int
    total_points: int


class LobbyResultsResponse(BaseModel):
    """Response returned after scoring a BR or FFA lobby."""

    lobby: LobbyRead
    standings: list[CumulativeStandingRead]
