import math
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_app_settings, get_db
from app.core.config import Settings
from app.models.match import Match
from app.models.tournament import Team, Tournament
from app.schemas.tournament import (
    GenerateBracketRequest,
    GenerateBracketResponse,
    TeamCreate,
    TeamRead,
    TournamentCreate,
    TournamentDetailRead,
    TournamentRead,
)
from app.services.bracket_engine import generate_single_elim_bracket
from app.services.discord_notifier import send_bracket_generated_notification

router = APIRouter(prefix="/tournaments", tags=["Tournaments"])


@router.get(
    "",
    response_model=list[TournamentRead],
    status_code=status.HTTP_200_OK,
    summary="List all tournaments",
)
async def list_tournaments(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[Tournament]:
    """Return all tournaments ordered from newest to oldest."""
    stmt = select(Tournament).order_by(Tournament.created_at.desc())
    return list((await session.execute(stmt)).scalars().all())


@router.post(
    "",
    response_model=TournamentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new tournament and competitive map pool",
)
async def create_tournament(
    payload: TournamentCreate,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Tournament:
    """Create a tournament with an ordered map pool."""
    tournament = Tournament(
        title=payload.title,
        game=payload.game,
        format=payload.format,
        map_pool=payload.map_pool,
        status="registration",
    )
    session.add(tournament)
    await session.commit()
    await session.refresh(tournament)
    return tournament


@router.get(
    "/{tournament_id}",
    response_model=TournamentDetailRead,
    status_code=status.HTTP_200_OK,
    summary="Retrieve tournament metadata, teams, and full bracket tree",
)
async def get_tournament(
    tournament_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Tournament:
    """Return full tournament details including teams and ordered bracket matches."""
    stmt = (
        select(Tournament)
        .where(Tournament.id == tournament_id)
        .options(
            selectinload(Tournament.teams),
            selectinload(Tournament.matches).selectinload(Match.vetoes),
        )
    )
    tournament = (await session.execute(stmt)).scalar_one_or_none()
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )
    return tournament


@router.post(
    "/{tournament_id}/teams",
    response_model=TeamRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a seeded team in a tournament",
)
async def register_team(
    tournament_id: UUID,
    payload: TeamCreate,
    session: Annotated[AsyncSession, Depends(get_db)],
) -> Team:
    """Register a team with a unique integer seed inside a tournament."""
    tournament = await session.get(Tournament, tournament_id)
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    if tournament.status != "registration":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot register teams after bracket generation has started.",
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
)
async def generate_bracket(
    tournament_id: UUID,
    background_tasks: BackgroundTasks,
    session: Annotated[AsyncSession, Depends(get_db)],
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
        matches=matches,
    )
