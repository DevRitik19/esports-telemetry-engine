from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class VetoUpdateData(BaseModel):
    """Telemetry payload for a map veto action."""

    step_order: int
    team_id: UUID | None
    action: Literal["ban", "pick", "decider"]
    map_name: str


class ScoreUpdateData(BaseModel):
    """Telemetry payload for a live score or round/map event."""

    event_id: UUID
    game_number: int
    event_type: str
    payload: dict[str, Any]
    score_a: int
    score_b: int


class MatchCompletedData(BaseModel):
    """Telemetry payload emitted when a match completes and advances the bracket."""

    winner_id: UUID
    score_a: int
    score_b: int
    next_match_id: UUID | None = None
    advanced_slot: Literal["team_a_id", "team_b_id"] | None = None


class MatchStatusUpdatedData(BaseModel):
    """Telemetry payload emitted when an H2H match lifecycle status changes."""

    event_id: UUID
    previous_status: str
    new_status: str
    reason: str | None = None
    actor_label: str | None = None
    changed_at: datetime


class ResultCorrectedData(BaseModel):
    """Telemetry payload emitted when a completed H2H match result is corrected."""

    event_id: UUID
    before: dict[str, Any]
    after: dict[str, Any]
    reason: str
    actor_label: str | None = None
    corrected_at: datetime
    next_match_id: UUID | None = None
    next_match_updated: bool = False


class TelemetryEvent(BaseModel):
    """Uniform JSON envelope pushed over WebSockets and Redis Pub/Sub."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "event_id": "550e8400-e29b-41d4-a716-446655440123",
                "event_type": "veto_update",
                "match_id": "550e8400-e29b-41d4-a716-446655440000",
                "tournament_id": "550e8400-e29b-41d4-a716-446655440099",
                "timestamp": "2026-12-08T12:30:00Z",
                "data": {
                    "step_order": 1,
                    "team_id": "550e8400-e29b-41d4-a716-446655440001",
                    "action": "ban",
                    "map_name": "Summit",
                },
            }
        }
    )

    event_id: UUID = Field(default_factory=uuid4)
    event_type: Literal[
        "veto_update",
        "score_update",
        "match_completed",
        "match_status_updated",
        "result_corrected",
        "standings_update",
        "bracket_update",
        "schedule_update",
        "tournament_deleted",
    ]
    match_id: UUID | None = None
    tournament_id: UUID | None = None
    lobby_id: UUID | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    data: dict[str, Any]
