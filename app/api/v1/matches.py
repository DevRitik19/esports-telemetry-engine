from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_db, get_redis_pubsub, require_admin_key
from app.core.config import Settings
from app.core.redis import RedisPubSubManager
from app.models.match import Match, MatchEvent
from app.schemas.events import (
    MatchCompletedData,
    ScoreUpdateData,
    TelemetryEvent,
    VetoUpdateData,
)
from app.schemas.tournament import (
    MapVetoRequest,
    MatchCompleteRequest,
    MatchCompleteResponse,
    MatchEventCreate,
    MatchEventRead,
    VetoSequenceResponse,
)
from app.services.bracket_engine import complete_match
from app.services.discord_notifier import send_match_completed_notification
from app.services.veto_engine import submit_veto_action

router = APIRouter(
    prefix="/matches",
    tags=["Matches"],
    dependencies=[Depends(require_admin_key)],
)


@router.post(
    "/{match_id}/veto",
    response_model=VetoSequenceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a map ban or pick in strict turn order",
)
async def submit_match_veto(
    match_id: UUID,
    payload: MapVetoRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> VetoSequenceResponse:
    """Record a map veto step, auto-assign decider after step 6, and broadcast telemetry."""
    match, recorded_steps, veto_complete = await submit_veto_action(
        session=session,
        match_id=match_id,
        team_id=payload.team_id,
        map_name=payload.map_name,
        action=payload.action,
    )

    for step in recorded_steps:
        event = TelemetryEvent(
            event_type="veto_update",
            match_id=match.id,
            tournament_id=match.tournament_id,
            data=VetoUpdateData(
                step_order=step.step_order,
                team_id=step.team_id,
                action=step.action,  # type: ignore[arg-type]
                map_name=step.map_name,
            ).model_dump(mode="json"),
        )
        await redis_pubsub.publish_match_event(match.id, event)
        await redis_pubsub.publish_tournament_event(match.tournament_id, event)

    return VetoSequenceResponse(
        match_id=match.id,
        best_of=match.best_of,
        recorded_steps=recorded_steps,  # type: ignore[arg-type]
        veto_complete=veto_complete,
    )


@router.post(
    "/{match_id}/events",
    response_model=MatchEventRead,
    status_code=status.HTTP_201_CREATED,
    summary="Append a live score update or round/map win event",
)
async def create_match_event(
    match_id: UUID,
    payload: MatchEventCreate,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> MatchEvent:
    """Persist a live match telemetry event and publish it over Redis Pub/Sub."""
    stmt = select(Match).where(Match.id == match_id).with_for_update()
    match = (await session.execute(stmt)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )

    if match.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot append telemetry events to a completed match.",
        )

    if payload.series_score_a is not None:
        match.score_a = payload.series_score_a
    if payload.series_score_b is not None:
        match.score_b = payload.series_score_b
    if match.status == "pending":
        match.status = "in_progress"

    match_event = MatchEvent(
        match_id=match.id,
        game_number=payload.game_number,
        event_type=payload.event_type,
        payload=payload.payload,
    )
    session.add(match_event)
    await session.commit()
    await session.refresh(match_event)

    telemetry = TelemetryEvent(
        event_type="score_update",
        match_id=match.id,
        tournament_id=match.tournament_id,
        data=ScoreUpdateData(
            event_id=match_event.id,
            game_number=match_event.game_number,
            event_type=match_event.event_type,
            payload=match_event.payload,
            score_a=match.score_a,
            score_b=match.score_b,
        ).model_dump(mode="json"),
    )
    await redis_pubsub.publish_match_event(match.id, telemetry)
    await redis_pubsub.publish_tournament_event(match.tournament_id, telemetry)

    return match_event


@router.post(
    "/{match_id}/complete",
    response_model=MatchCompleteResponse,
    status_code=status.HTTP_200_OK,
    summary="Finalize match winner and advance bracket atomically",
)
async def finalize_match(
    match_id: UUID,
    payload: MatchCompleteRequest,
    background_tasks: BackgroundTasks,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> MatchCompleteResponse:
    """Mark a match complete, advance the winner to the parent match, and notify subscribers."""
    match, advanced_to_match_id, advanced_slot = await complete_match(
        session=session,
        match_id=match_id,
        winner_id=payload.winner_id,
        score_a=payload.score_a,
        score_b=payload.score_b,
    )

    telemetry = TelemetryEvent(
        event_type="match_completed",
        match_id=match.id,
        tournament_id=match.tournament_id,
        data=MatchCompletedData(
            winner_id=payload.winner_id,
            score_a=match.score_a,
            score_b=match.score_b,
            next_match_id=advanced_to_match_id,
            advanced_slot=advanced_slot,
        ).model_dump(mode="json"),
    )
    await redis_pubsub.publish_match_event(match.id, telemetry)
    await redis_pubsub.publish_tournament_event(match.tournament_id, telemetry)

    team_a_label = f"[{match.team_a.tag}] {match.team_a.name}" if match.team_a else "Team A"
    team_b_label = f"[{match.team_b.tag}] {match.team_b.name}" if match.team_b else "Team B"
    winner_label = team_a_label if payload.winner_id == match.team_a_id else team_b_label

    background_tasks.add_task(
        send_match_completed_notification,
        settings.DISCORD_WEBHOOK_URL,
        match.tournament.title,
        match.round_number,
        match.match_number,
        team_a_label,
        team_b_label,
        match.score_a,
        match.score_b,
        winner_label,
    )

    return MatchCompleteResponse(
        match=match,  # type: ignore[arg-type]
        advanced_to_match_id=advanced_to_match_id,
        advanced_slot=advanced_slot,
    )
