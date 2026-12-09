from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db, get_redis_pubsub, require_admin_key
from app.core.redis import RedisPubSubManager
from app.models.tournament import Team
from app.schemas.events import TelemetryEvent
from app.schemas.lobby import (
    LobbyCreate,
    LobbyRead,
    LobbyResultsResponse,
    LobbyResultsSubmit,
)
from app.services.lobby_engine import (
    build_lobby_read,
    create_lobby,
    get_tournament_lobbies,
    record_lobby_results,
)

router = APIRouter(tags=["Lobbies & Standings"])


@router.get(
    "/tournaments/{tournament_id}/lobbies",
    response_model=list[LobbyRead],
    status_code=status.HTTP_200_OK,
    summary="List all lobbies and per-team breakdowns for a tournament",
)
async def list_tournament_lobbies(
    tournament_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[LobbyRead]:
    """Return all lobbies ordered by lobby_number with full per-team scoring details."""
    return await get_tournament_lobbies(session=session, tournament_id=tournament_id)


@router.post(
    "/tournaments/{tournament_id}/lobbies",
    response_model=LobbyRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a Battle Royale or Solo FFA lobby for a tournament",
    dependencies=[Depends(require_admin_key)],
)
async def create_tournament_lobby(
    tournament_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
    payload: Annotated[LobbyCreate | None, Body()] = None,
) -> LobbyRead:
    """Create a lobby for Battle Royale (BGMI, Free Fire) or Solo FFA (Smash Karts)."""
    config = payload or LobbyCreate()
    lobby = await create_lobby(
        session=session,
        tournament_id=tournament_id,
        name=config.name,
        lobby_number=config.lobby_number,
        map_name=config.map_name,
    )
    lobby_read = build_lobby_read(lobby, teams_by_id={})

    await redis_pubsub.publish_tournament_event(
        tournament_id,
        TelemetryEvent(
            event_type="standings_update",
            tournament_id=tournament_id,
            lobby_id=lobby.id,
            data={"lobby_created": lobby_read.model_dump(mode="json")},
        ),
    )
    return lobby_read


@router.post(
    "/lobbies/{lobby_id}/results",
    response_model=LobbyResultsResponse,
    status_code=status.HTTP_200_OK,
    summary="Submit or update placements and kills for a Battle Royale or Solo FFA lobby",
    dependencies=[Depends(require_admin_key)],
)
async def submit_lobby_results(
    lobby_id: UUID,
    payload: LobbyResultsSubmit,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> LobbyResultsResponse:
    """Score placements + kills from rules_config, update cumulative standings, and broadcast."""
    tournament, lobby, standings = await record_lobby_results(
        session=session,
        lobby_id=lobby_id,
        results=payload.results,
    )

    teams_stmt = select(Team).where(Team.tournament_id == tournament.id)
    teams = list((await session.execute(teams_stmt)).scalars().all())
    lobby_read = build_lobby_read(lobby, teams_by_id={t.id: t for t in teams})

    await redis_pubsub.publish_tournament_event(
        tournament.id,
        TelemetryEvent(
            event_type="standings_update",
            tournament_id=tournament.id,
            lobby_id=lobby.id,
            data={
                "lobby": lobby_read.model_dump(mode="json"),
                "standings": [s.model_dump(mode="json") for s in standings],
            },
        ),
    )

    return LobbyResultsResponse(lobby=lobby_read, standings=standings)
