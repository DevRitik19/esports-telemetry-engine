from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.presets import FormatType, GameTitle, get_game_preset
from app.schemas.lobby import (
    CumulativeStandingRead,
    LobbyCreate,
    LobbyRead,
    LobbyResultEntry,
    LobbyResultsResponse,
    LobbyResultsSubmit,
    LobbyStandingRead,
)


class TournamentCreate(BaseModel):
    """Request payload for creating a new multi-game tournament."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "title": "CODM Collegiate Championship 2026",
                "game_title": "codm",
                "format_type": "head_to_head",
                "veto_enabled": True,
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
    game: str | None = Field(default=None, min_length=2, max_length=64)
    game_title: GameTitle | None = None
    format: str | None = Field(default=None, max_length=32)
    format_type: FormatType | None = None
    veto_enabled: bool | None = None
    map_pool: list[str] | None = None
    rules_config: dict[str, Any] | None = None
    registration_closes_at: datetime | None = None
    starts_at: datetime | None = None

    @field_validator("map_pool")
    @classmethod
    def validate_map_pool(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [m.strip() for m in value if m.strip()]
        if len(cleaned) != len(value):
            raise ValueError("map_pool cannot contain blank map names.")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("map_pool entries must be unique.")
        return cleaned

    @model_validator(mode="after")
    def populate_game_defaults(self) -> "TournamentCreate":
        resolved_game = (self.game_title or self.game or "codm").lower()
        preset = get_game_preset(resolved_game)

        self.game_title = preset.game_title if resolved_game in {
            "codm",
            "bgmi",
            "free_fire",
            "fifa",
            "smash_karts",
        } else self.game_title or "codm"
        self.game = self.game or resolved_game

        if self.format_type is None:
            if self.format in {"battle_royale", "ffa_lobby", "head_to_head"}:
                self.format_type = self.format  # type: ignore[assignment]
            else:
                self.format_type = preset.format_type

        if self.format is None:
            self.format = (
                "single_elim"
                if self.format_type == "head_to_head"
                else self.format_type
            )

        if self.veto_enabled is None:
            self.veto_enabled = preset.veto_enabled

        if self.map_pool is None:
            self.map_pool = list(preset.default_map_pool)

        if self.rules_config is None:
            self.rules_config = dict(preset.rules_config)

        return self


class TournamentRead(BaseModel):
    """Tournament summary response."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    game: str
    game_title: str
    format: str
    format_type: str
    veto_enabled: bool
    status: str
    map_pool: list[str]
    rules_config: dict[str, Any]
    registration_closes_at: datetime | None = None
    starts_at: datetime | None = None
    participant_count: int = 0
    created_at: datetime


class TournamentScheduleUpdate(BaseModel):
    """Request payload for updating tournament registration/kickoff timeline or status."""

    registration_closes_at: datetime | None = None
    starts_at: datetime | None = None
    status: Literal["upcoming", "live", "registration", "active", "completed"] | None = None


class TeamCreate(BaseModel):
    """Request payload for registering a seeded team, squad, or solo player."""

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
    """Registered team, squad, or solo player response."""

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


class MatchTeamSummary(BaseModel):
    """Team metadata embedded in match detail responses."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    tag: str
    seed: int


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


class MatchDetailRead(BaseModel):
    """Public enriched match detail view including teams, vetoes, and persisted events."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tournament_id: UUID
    tournament_title: str
    game_title: str
    format_type: str
    veto_enabled: bool
    round_number: int
    match_number: int
    best_of: int
    status: str
    scheduled_at: datetime | None = None
    team_a: MatchTeamSummary | None = None
    team_b: MatchTeamSummary | None = None
    winner_id: UUID | None = None
    score_a: int
    score_b: int
    next_match_id: UUID | None = None
    created_at: datetime
    completed_at: datetime | None = None
    vetoes: list[MapVetoRead] = Field(default_factory=list)
    events: list[MatchEventRead] = Field(default_factory=list)


class MatchStatusUpdate(BaseModel):
    """Request payload for updating an H2H match lifecycle status."""

    status: Literal["live", "paused", "completed", "cancelled"]
    reason: str | None = Field(default=None, max_length=280)
    actor_label: str | None = Field(default=None, max_length=80)

    @field_validator("reason", "actor_label", mode="before")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value


class MatchStatusResponse(BaseModel):
    """Response returned after transitioning an H2H match lifecycle status."""

    match: MatchDetailRead
    previous_status: str
    event: MatchEventRead


class MatchResultCorrectionRequest(BaseModel):
    """Request payload for correcting a completed H2H match result with audit metadata."""

    winner_id: UUID
    score_a: int = Field(..., ge=0)
    score_b: int = Field(..., ge=0)
    reason: str = Field(..., min_length=3, max_length=280)
    actor_label: str | None = Field(default=None, max_length=80)

    @field_validator("reason")
    @classmethod
    def validate_meaningful_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("A meaningful correction reason (at least 3 characters) is required.")
        return cleaned

    @field_validator("actor_label", mode="before")
    @classmethod
    def strip_actor_label(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value


class MatchResultCorrectionResponse(BaseModel):
    """Response returned after atomically correcting a completed H2H match result."""

    match: MatchDetailRead
    event: MatchEventRead
    next_match_updated: bool = False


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

    best_of: Literal[1, 3, 5] = 3


class GenerateBracketResponse(BaseModel):
    """Response returned when a tournament bracket is generated."""

    tournament_id: UUID
    status: str
    total_rounds: int
    total_matches: int
    matches: list[MatchRead]


class TournamentDetailRead(TournamentRead):
    """Full tournament view including teams, bracket matches, lobbies, and standings."""

    teams: list[TeamRead] = Field(default_factory=list)
    matches: list[MatchRead] = Field(default_factory=list)
    lobbies: list[LobbyRead] = Field(default_factory=list)
    standings: list[CumulativeStandingRead] = Field(default_factory=list)


__all__ = [
    "CumulativeStandingRead",
    "GenerateBracketRequest",
    "GenerateBracketResponse",
    "LobbyCreate",
    "LobbyRead",
    "LobbyResultEntry",
    "LobbyResultsResponse",
    "LobbyResultsSubmit",
    "LobbyStandingRead",
    "MapVetoRead",
    "MapVetoRequest",
    "MatchCompleteRequest",
    "MatchCompleteResponse",
    "MatchDetailRead",
    "MatchEventCreate",
    "MatchEventRead",
    "MatchRead",
    "MatchResultCorrectionRequest",
    "MatchResultCorrectionResponse",
    "MatchStatusResponse",
    "MatchStatusUpdate",
    "MatchTeamSummary",
    "TeamCreate",
    "TeamRead",
    "TournamentCreate",
    "TournamentDetailRead",
    "TournamentRead",
    "TournamentScheduleUpdate",
    "VetoSequenceResponse",
]
