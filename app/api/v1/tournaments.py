import math
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Body,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_app_settings, get_db, get_redis_pubsub, require_admin_key
from app.core.config import Settings
from app.core.redis import RedisPubSubManager
from app.models.lobby import Lobby
from app.models.match import Match
from app.models.tournament import Team, Tournament
from app.schemas.events import TelemetryEvent
from app.schemas.tournament import (
    CumulativeStandingRead,
    GenerateBracketRequest,
    GenerateBracketResponse,
    TeamCreate,
    TeamRead,
    TournamentCreate,
    TournamentDetailRead,
    TournamentRead,
    TournamentScheduleUpdate,
)
from app.services.bracket_engine import generate_single_elim_bracket
from app.services.discord_notifier import send_bracket_generated_notification
from app.services.lobby_engine import (
    LOBBY_FORMATS,
    build_lobby_read,
    get_tournament_standings,
)

router = APIRouter(prefix="/tournaments", tags=["Tournaments"])


def _to_tournament_read(tournament: Tournament, participant_count: int) -> TournamentRead:
    return TournamentRead(
        id=tournament.id,
        title=tournament.title,
        game=tournament.game,
        game_title=tournament.game_title,
        format=tournament.format,
        format_type=tournament.format_type,
        veto_enabled=tournament.veto_enabled,
        status=tournament.status,
        map_pool=tournament.map_pool,
        rules_config=tournament.rules_config,
        registration_closes_at=tournament.registration_closes_at,
        starts_at=tournament.starts_at,
        participant_count=participant_count,
        created_at=tournament.created_at,
    )


@router.get(
    "",
    response_model=list[TournamentRead],
    status_code=status.HTTP_200_OK,
    summary="List all tournaments with optional game filter",
)
async def list_tournaments(
    session: Annotated[AsyncSession, Depends(get_db)],
    game_title: Annotated[str | None, Query()] = None,
) -> list[TournamentRead]:
    """Return all tournaments ordered from newest to oldest."""
    stmt = (
        select(Tournament)
        .options(selectinload(Tournament.teams))
        .order_by(Tournament.created_at.desc())
    )
    if game_title:
        stmt = stmt.where(Tournament.game_title == game_title.lower())
    tournaments = list((await session.execute(stmt)).scalars().all())
    return [_to_tournament_read(t, len(t.teams)) for t in tournaments]


@router.post(
    "",
    response_model=TournamentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new multi-game tournament and scoring configuration",
    dependencies=[Depends(require_admin_key)],
)
async def create_tournament(
    payload: TournamentCreate,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> TournamentRead:
    """Create a tournament with game-specific format, veto rules, and scoring config."""
    tournament = Tournament(
        title=payload.title,
        game=payload.game or "codm",
        game_title=payload.game_title or "codm",
        format=payload.format or "single_elim",
        format_type=payload.format_type or "head_to_head",
        veto_enabled=bool(payload.veto_enabled),
        map_pool=payload.map_pool or [],
        rules_config=payload.rules_config or {},
        registration_closes_at=payload.registration_closes_at,
        starts_at=payload.starts_at,
        status="registration",
    )
    session.add(tournament)
    await session.commit()
    await session.refresh(tournament)
    return _to_tournament_read(tournament, participant_count=0)


@router.get(
    "/{tournament_id}",
    response_model=TournamentDetailRead,
    status_code=status.HTTP_200_OK,
    summary="Retrieve tournament metadata, teams, bracket tree, lobbies, and standings",
)
async def get_tournament(
    tournament_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> TournamentDetailRead:
    """Return full tournament details including teams, bracket matches, lobbies, and standings."""
    stmt = (
        select(Tournament)
        .where(Tournament.id == tournament_id)
        .options(
            selectinload(Tournament.teams),
            selectinload(Tournament.matches).selectinload(Match.vetoes),
            selectinload(Tournament.lobbies).selectinload(Lobby.results),
        )
    )
    tournament = (await session.execute(stmt)).scalar_one_or_none()
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    teams_by_id = {team.id: team for team in tournament.teams}
    lobby_reads = [build_lobby_read(lobby, teams_by_id) for lobby in tournament.lobbies]
    standings: list[CumulativeStandingRead] = []
    if tournament.format_type in LOBBY_FORMATS:
        standings = await get_tournament_standings(session, tournament.id)

    return TournamentDetailRead(
        id=tournament.id,
        title=tournament.title,
        game=tournament.game,
        game_title=tournament.game_title,
        format=tournament.format,
        format_type=tournament.format_type,
        veto_enabled=tournament.veto_enabled,
        status=tournament.status,
        map_pool=tournament.map_pool,
        rules_config=tournament.rules_config,
        registration_closes_at=tournament.registration_closes_at,
        starts_at=tournament.starts_at,
        participant_count=len(tournament.teams),
        created_at=tournament.created_at,
        teams=tournament.teams,  # type: ignore[arg-type]
        matches=tournament.matches,  # type: ignore[arg-type]
        lobbies=lobby_reads,
        standings=standings,
    )


@router.get(
    "/{tournament_id}/standings",
    response_model=list[CumulativeStandingRead],
    status_code=status.HTTP_200_OK,
    summary="Retrieve cumulative Battle Royale or Solo FFA tournament standings",
)
async def list_tournament_standings(
    tournament_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[CumulativeStandingRead]:
    """Return cumulative leaderboard sorted by total points, wins, and kills."""
    tournament = await session.get(Tournament, tournament_id)
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )
    return await get_tournament_standings(session, tournament_id)


@router.post(
    "/{tournament_id}/teams",
    response_model=TeamRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a seeded team, squad, or solo player in a tournament",
    dependencies=[Depends(require_admin_key)],
)
async def register_team(
    tournament_id: UUID,
    payload: TeamCreate,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Team:
    """Register a participant with a unique integer seed inside a tournament."""
    tournament = await session.get(Tournament, tournament_id)
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    if tournament.format_type == "head_to_head" and tournament.status not in {"registration", "upcoming"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot register teams after bracket generation has started.",
        )

    if tournament.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot register participants in a completed tournament.",
        )

    existing_seed_stmt = select(Team.id).where(
        Team.tournament_id == tournament_id,
        Team.seed == payload.seed,
    )
    if (await session.execute(existing_seed_stmt)).scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Seed {payload.seed} is already assigned in tournament {tournament_id}.",
        )

    team = Team(
        tournament_id=tournament_id,
        name=payload.name,
        tag=payload.tag,
        seed=payload.seed,
    )
    session.add(team)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Seed {payload.seed} is already assigned in tournament {tournament_id}.",
        ) from exc

    await session.refresh(team)
    return team


@router.post(
    "/{tournament_id}/generate-bracket",
    response_model=GenerateBracketResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Generate a seeded single-elimination bracket",
    dependencies=[Depends(require_admin_key)],
)
async def generate_bracket(
    tournament_id: UUID,
    background_tasks: BackgroundTasks,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
    settings: Annotated[Settings, Depends(get_app_settings)],
    payload: Annotated[GenerateBracketRequest | None, Body()] = None,
) -> GenerateBracketResponse:
    """Build the single-elimination binary match tree for 4, 8, or 16 seeded teams."""
    config = payload or GenerateBracketRequest()
    tournament, matches = await generate_single_elim_bracket(
        session=session,
        tournament_id=tournament_id,
        best_of=config.best_of,
    )

    total_rounds = int(math.log2(len(tournament.teams)))
    await redis_pubsub.publish_tournament_event(
        tournament.id,
        TelemetryEvent(
            event_type="bracket_update",
            tournament_id=tournament.id,
            data={
                "status": tournament.status,
                "total_rounds": total_rounds,
                "total_matches": len(matches),
            },
        ),
    )

    background_tasks.add_task(
        send_bracket_generated_notification,
        settings.DISCORD_WEBHOOK_URL,
        tournament.title,
        tournament.game,
        len(tournament.teams),
        len(matches),
    )

    return GenerateBracketResponse(
        tournament_id=tournament.id,
        status=tournament.status,
        total_rounds=total_rounds,
        total_matches=len(matches),
        matches=matches,  # type: ignore[arg-type]
    )


@router.patch(
    "/{tournament_id}/schedule",
    response_model=TournamentRead,
    status_code=status.HTTP_200_OK,
    summary="Update tournament registration deadline, kickoff time, or status",
    dependencies=[Depends(require_admin_key)],
)
async def update_tournament_schedule(
    tournament_id: UUID,
    payload: TournamentScheduleUpdate,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> TournamentRead:
    """Update registration_closes_at, starts_at, or status and broadcast schedule_update."""
    stmt = (
        select(Tournament)
        .where(Tournament.id == tournament_id)
        .options(selectinload(Tournament.teams))
    )
    tournament = (await session.execute(stmt)).scalar_one_or_none()
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    fields_set = payload.model_fields_set
    if "registration_closes_at" in fields_set:
        tournament.registration_closes_at = payload.registration_closes_at
    if "starts_at" in fields_set:
        tournament.starts_at = payload.starts_at
    if "status" in fields_set and payload.status is not None:
        tournament.status = payload.status

    await session.commit()
    await session.refresh(tournament)

    read_model = _to_tournament_read(tournament, len(tournament.teams))
    await redis_pubsub.publish_tournament_event(
        tournament.id,
        TelemetryEvent(
            event_type="schedule_update",
            tournament_id=tournament.id,
            data={
                "registration_closes_at": (
                    tournament.registration_closes_at.isoformat()
                    if tournament.registration_closes_at
                    else None
                ),
                "starts_at": (
                    tournament.starts_at.isoformat() if tournament.starts_at else None
                ),
                "status": tournament.status,
            },
        ),
    )
    return read_model


@router.delete(
    "/{tournament_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a tournament and all child teams, matches, lobbies, and standings",
    dependencies=[Depends(require_admin_key)],
)
async def delete_tournament(
    tournament_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
    redis_pubsub: Annotated[RedisPubSubManager, Depends(get_redis_pubsub)],
) -> Response:
    """Cascade-delete a tournament and broadcast tournament_deleted over WebSockets."""
    stmt = (
        select(Tournament)
        .where(Tournament.id == tournament_id)
        .options(
            selectinload(Tournament.teams),
            selectinload(Tournament.matches).selectinload(Match.vetoes),
            selectinload(Tournament.matches).selectinload(Match.events),
            selectinload(Tournament.lobbies).selectinload(Lobby.results),
        )
    )
    tournament = (await session.execute(stmt)).scalar_one_or_none()
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    await session.execute(
        update(Match)
        .where(Match.tournament_id == tournament_id)
        .values(next_match_id=None)
    )
    await session.delete(tournament)
    await session.commit()

    await redis_pubsub.publish_tournament_event(
        tournament_id,
        TelemetryEvent(
            event_type="tournament_deleted",
            tournament_id=tournament_id,
            data={"tournament_id": str(tournament_id)},
        ),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
