from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_app_settings, get_db, get_redis_pubsub, require_admin_key
from app.core.config import Settings
from app.core.redis import RedisPubSubManager
from app.models.match import Match, MatchEvent
from app.schemas.events import (
    MatchCompletedData,
    MatchStatusUpdatedData,
    ResultCorrectedData,
    ScoreUpdateData,
    TelemetryEvent,
    VetoUpdateData,
)
from app.schemas.tournament import (
    MapVetoRequest,
    MatchCompleteRequest,
    MatchCompleteResponse,
    MatchDetailRead,
    MatchEventCreate,
    MatchEventRead,
    MatchResultCorrectionRequest,
    MatchResultCorrectionResponse,
    MatchStatusResponse,
    MatchStatusUpdate,
    MatchTeamSummary,
    VetoSequenceResponse,
)
from app.services.bracket_engine import (
    complete_match,
    correct_match_result,
    get_match_with_details,
    transition_match_status,
)
from app.services.discord_notifier import send_match_completed_notification
from app.services.veto_engine import submit_veto_action

router = APIRouter(
    prefix="/matches",
    tags=["Matches"],
)


def _build_match_detail_read(match: Match) -> MatchDetailRead:
    """Serialize an eager-loaded Match ORM instance into MatchDetailRead."""
    tournament = match.tournament
    ordered_vetoes = sorted(match.vetoes, key=lambda v: v.step_order)
    ordered_events = sorted(
        match.events,
        key=lambda e: (e.created_at, e.game_number, str(e.id)),
    )

    return MatchDetailRead(
        id=match.id,
        tournament_id=match.tournament_id,
        tournament_title=tournament.title,
        game_title=tournament.game_title,
        format_type=tournament.format_type,
        veto_enabled=tournament.veto_enabled,
        round_number=match.round_number,
        match_number=match.match_number,
        best_of=match.best_of,
        status=match.status,
        scheduled_at=tournament.starts_at,
        team_a=(
            MatchTeamSummary.model_validate(match.team_a)
            if match.team_a is not None
            else None
        ),
        team_b=(
            MatchTeamSummary.model_validate(match.team_b)
            if match.team_b is not None
            else None
        ),
        winner_id=match.winner_id,
        score_a=match.score_a,
        score_b=match.score_b,
        next_match_id=match.next_match_id,
        created_at=match.created_at,
        completed_at=match.completed_at,
        vetoes=ordered_vetoes,  # type: ignore[arg-type]
        events=ordered_events,  # type: ignore[arg-type]
    )


@router.get(
    "/{match_id}",
    response_model=MatchDetailRead,
    status_code=status.HTTP_200_OK,
    summary="Retrieve match details, teams, veto history, and persisted telemetry events",
)
async def get_match_detail(
    match_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> MatchDetailRead:
    """Return an enriched public view of a head-to-head match and its full event log."""
    match = await get_match_with_details(session=session, match_id=match_id)
    return _build_match_detail_read(match)


@router.patch(
    "/{match_id}/status",
    response_model=MatchStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Transition an H2H match lifecycle status with audit event persistence",
    dependencies=[Depends(require_admin_key)],
)
async def update_match_status(
    match_id: UUID,
    payload: MatchStatusUpdate,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> MatchStatusResponse:
    """Apply a validated lifecycle transition, persist an audit MatchEvent, and broadcast."""
    match, previous_status, audit_event = await transition_match_status(
        session=session,
        match_id=match_id,
        target_status=payload.status,
        reason=payload.reason,
        actor_label=payload.actor_label,
    )

    changed_raw = audit_event.payload.get("changed_at")
    telemetry = TelemetryEvent(
        event_id=audit_event.id,
        event_type="match_status_updated",
        match_id=match.id,
        tournament_id=match.tournament_id,
        data=MatchStatusUpdatedData(
            event_id=audit_event.id,
            previous_status=previous_status,
            new_status=match.status,
            reason=payload.reason,
            actor_label=payload.actor_label,
            changed_at=changed_raw or audit_event.created_at,
        ).model_dump(mode="json"),
    )
    await redis_pubsub.publish_match_event(match.id, telemetry)
    await redis_pubsub.publish_tournament_event(match.tournament_id, telemetry)

    return MatchStatusResponse(
        match=_build_match_detail_read(match),
        previous_status=previous_status,
        event=audit_event,  # type: ignore[arg-type]
    )


@router.patch(
    "/{match_id}/result",
    response_model=MatchResultCorrectionResponse,
    status_code=status.HTTP_200_OK,
    summary="Safely correct a completed H2H match result with downstream bracket guards",
    dependencies=[Depends(require_admin_key)],
)
async def correct_completed_match_result(
    match_id: UUID,
    payload: MatchResultCorrectionRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> MatchResultCorrectionResponse:
    """Correct scores or winner on a completed H2H match, persist audit, and broadcast."""
    match, audit_event, next_match_updated = await correct_match_result(
        session=session,
        match_id=match_id,
        winner_id=payload.winner_id,
        score_a=payload.score_a,
        score_b=payload.score_b,
        reason=payload.reason,
        actor_label=payload.actor_label,
    )

    corrected_raw = audit_event.payload.get("corrected_at")
    telemetry = TelemetryEvent(
        event_id=audit_event.id,
        event_type="result_corrected",
        match_id=match.id,
        tournament_id=match.tournament_id,
        data=ResultCorrectedData(
            event_id=audit_event.id,
            before=audit_event.payload.get("before", {}),
            after=audit_event.payload.get("after", {}),
            reason=payload.reason,
            actor_label=payload.actor_label,
            corrected_at=corrected_raw or audit_event.created_at,
            next_match_id=match.next_match_id if next_match_updated else None,
            next_match_updated=next_match_updated,
        ).model_dump(mode="json"),
    )
    await redis_pubsub.publish_match_event(match.id, telemetry)
    await redis_pubsub.publish_tournament_event(match.tournament_id, telemetry)

    return MatchResultCorrectionResponse(
        match=_build_match_detail_read(match),
        event=audit_event,  # type: ignore[arg-type]
        next_match_updated=next_match_updated,
    )


@router.post(
    "/{match_id}/veto",
    response_model=VetoSequenceResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a map ban or pick in strict turn order",
    dependencies=[Depends(require_admin_key)],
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
            event_id=step.id,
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
    dependencies=[Depends(require_admin_key)],
)
async def create_match_event(
    match_id: UUID,
    payload: MatchEventCreate,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> MatchEvent:
    """Persist a live match telemetry event and publish it over Redis Pub/Sub."""
    try:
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

        if match.status in {"paused", "cancelled"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot append telemetry events while match is '{match.status}'.",
            )

        if payload.series_score_a is not None:
            match.score_a = payload.series_score_a
        if payload.series_score_b is not None:
            match.score_b = payload.series_score_b
        if match.status in {"pending", "scheduled"}:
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
    except Exception:
        await session.rollback()
        raise

    telemetry = TelemetryEvent(
        event_id=match_event.id,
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
    dependencies=[Depends(require_admin_key)],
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

    completion_event_id = uuid5(
        NAMESPACE_URL,
        (
            f"match_completed:{match.id}:{match.completed_at.isoformat()}"
            if match.completed_at is not None
            else f"match_completed:{match.id}:completed"
        ),
    )
    telemetry = TelemetryEvent(
        event_id=completion_event_id,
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
