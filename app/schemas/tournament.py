from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TournamentCreate(BaseModel):
    """Request payload for creating a new tournament."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "title": "CODM Collegiate Championship 2026",
                "game": "codm",
                "format": "single_elim",
                "map_pool": [
                    "Summit",
                    "Hacienda",
                    "Apocalypse",
                    "Firing Range",
                    "Coastal",
                    "Raid",
                    "Standoff",
                ],
            }
        }
    )

    title: str = Field(..., min_length=2, max_length=200)
    game: str = Field(default="codm", min_length=2, max_length=64)
    format: Literal["single_elim"] = "single_elim"
    map_pool: list[str] = Field(..., min_length=1)

    @field_validator("map_pool")
    @classmethod
    def validate_map_pool(cls, value: list[str]) -> list[str]:
        cleaned = [m.strip() for m in value if m.strip()]
        if len(cleaned) != len(value):
            raise ValueError("map_pool cannot contain blank map names.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("map_pool entries must be unique.")
        return cleaned


class TournamentRead(BaseModel):
    """Tournament summary response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    game: str
    format: str
    status: str
    map_pool: list[str]
    created_at: datetime


class TeamCreate(BaseModel):
    """Request payload for registering a seeded team."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Apex Predators",
                "tag": "APEX",
                "seed": 1,
            }
        }
    )

    name: str = Field(..., min_length=2, max_length=120)
    tag: str = Field(..., min_length=2, max_length=5)
    seed: int = Field(..., ge=1)

    @field_validator("tag")
    @classmethod
    def normalize_tag(cls, value: str) -> str:
        stripped = value.strip()
        if not 2 <= len(stripped) <= 5:
            raise ValueError("Team tag must be 2 to 5 characters.")
        return stripped.upper()


class TeamRead(BaseModel):
    """Registered team response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tournament_id: UUID
    name: str
    tag: str
    seed: int
    created_at: datetime


class MapVetoRequest(BaseModel):
    """Request payload for submitting a map ban or pick."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "team_id": "550e8400-e29b-41d4-a716-446655440001",
                "action": "ban",
                "map_name": "Summit",
            }
        }
    )

    team_id: UUID
    map_name: str = Field(..., min_length=1, max_length=100)
    action: Literal["ban", "pick"] | None = None


class MapVetoRead(BaseModel):
    """Persisted map veto step."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    match_id: UUID
    step_order: int
    team_id: UUID | None
    action: Literal["ban", "pick", "decider"]
    map_name: str
    created_at: datetime


class VetoSequenceResponse(BaseModel):
    """Response returned after recording a veto action (includes auto-decider if step 6)."""

    match_id: UUID
    best_of: int
    recorded_steps: list[MapVetoRead]
    veto_complete: bool


class MatchEventCreate(BaseModel):
    """Request payload for appending a live match telemetry or score event."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "game_number": 1,
                "event_type": "score_update",
                "payload": {
                    "mode": "Hardpoint",
                    "map": "Summit",
                    "score_a": 185,
                    "score_b": 142,
                },
                "series_score_a": 0,
                "series_score_b": 0,
            }
        }
    )

    game_number: int = Field(default=1, ge=1)
    event_type: str = Field(..., min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    series_score_a: int | None = Field(default=None, ge=0)
    series_score_b: int | None = Field(default=None, ge=0)


class MatchEventRead(BaseModel):
    """Persisted match telemetry event."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    match_id: UUID
    game_number: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class MatchCompleteRequest(BaseModel):
    """Request payload for finalizing a match winner."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "winner_id": "550e8400-e29b-41d4-a716-446655440001",
                "score_a": 2,
                "score_b": 1,
            }
        }
    )

    winner_id: UUID
    score_a: int | None = Field(default=None, ge=0)
    score_b: int | None = Field(default=None, ge=0)


class MatchRead(BaseModel):
    """Match representation including veto history."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tournament_id: UUID
    round_number: int
    match_number: int
    best_of: int
    status: str
    team_a_id: UUID | None
    team_b_id: UUID | None
    winner_id: UUID | None
    score_a: int
    score_b: int
    next_match_id: UUID | None
    created_at: datetime
    completed_at: datetime | None
    vetoes: list[MapVetoRead] = Field(default_factory=list)


class MatchCompleteResponse(BaseModel):
    """Response returned upon completing a match and advancing the winner."""

    match: MatchRead
    advanced_to_match_id: UUID | None = None
    advanced_slot: Literal["team_a_id", "team_b_id"] | None = None


class GenerateBracketRequest(BaseModel):
    """Optional configuration for generated bracket matches."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "best_of": 3,
            }
        }
    )

    best_of: Literal[1, 3] = 3


class GenerateBracketResponse(BaseModel):
    """Response returned when a tournament bracket is generated."""

    tournament_id: UUID
    status: str
    total_rounds: int
    total_matches: int
    matches: list[MatchRead]


class TournamentDetailRead(TournamentRead):
    """Full tournament view including registered teams and bracket tree."""

    teams: list[TeamRead] = Field(default_factory=list)
    matches: list[MatchRead] = Field(default_factory=list)
