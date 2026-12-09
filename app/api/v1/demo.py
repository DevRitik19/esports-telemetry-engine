from typing import Annotated

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import get_db
from app.models.tournament import Tournament
from app.schemas.tournament import TournamentRead
from app.services.demo_seeder import seed_all_five_games

router = APIRouter(prefix="/demo", tags=["Demo"])


@router.post(
    "/seed",
    response_model=list[TournamentRead],
    status_code=status.HTTP_201_CREATED,
    summary="Seed sample tournaments for all 5 supported games",
)
async def seed_demo_hub(
    session: Annotated[AsyncSession, Depends(get_db)],
) -> list[TournamentRead]:
    """Populate CODM, BGMI, Free Fire, FIFA / EA FC, and Smash Karts tournaments."""
    tournaments = await seed_all_five_games(session)
    ids = [t.id for t in tournaments]
    stmt = (
        select(Tournament)
        .where(Tournament.id.in_(ids))
        .options(selectinload(Tournament.teams))
        .order_by(Tournament.created_at.desc())
    )
    loaded = list((await session.execute(stmt)).scalars().all())
    return [
        TournamentRead(
            id=t.id,
            title=t.title,
            game=t.game,
            game_title=t.game_title,
            format=t.format,
            format_type=t.format_type,
            veto_enabled=t.veto_enabled,
            status=t.status,
            map_pool=t.map_pool,
            rules_config=t.rules_config,
            participant_count=len(t.teams),
            created_at=t.created_at,
        )
        for t in loaded
    ]
