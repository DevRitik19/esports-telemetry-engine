from typing import Literal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.match import MapVeto, Match

VetoStep = tuple[Literal["A", "B"] | None, Literal["ban", "pick", "decider"]]

BO1_SEQUENCE: tuple[VetoStep, ...] = (
    ("A", "ban"),
    ("B", "ban"),
    ("A", "ban"),
    ("B", "ban"),
    ("A", "ban"),
    ("B", "ban"),
    (None, "decider"),
)

BO3_SEQUENCE: tuple[VetoStep, ...] = (
    ("A", "ban"),
    ("B", "ban"),
    ("A", "pick"),
    ("B", "pick"),
    ("A", "ban"),
    ("B", "ban"),
    (None, "decider"),
)

BO5_SEQUENCE: tuple[VetoStep, ...] = (
    ("A", "ban"),
    ("B", "ban"),
    ("A", "pick"),
    ("B", "pick"),
    ("A", "pick"),
    ("B", "pick"),
    (None, "decider"),
)

SEQUENCES_BY_BEST_OF: dict[int, tuple[VetoStep, ...]] = {
    1: BO1_SEQUENCE,
    3: BO3_SEQUENCE,
    5: BO5_SEQUENCE,
}


async def submit_veto_action(
    session: AsyncSession,
    match_id: UUID,
    team_id: UUID,
    map_name: str,
    action: Literal["ban", "pick"] | None = None,
) -> tuple[Match, list[MapVeto], bool]:
    """Validate and record a map veto step in strict turn order.

    Automatically persists step 7 (the remaining map) as `decider` once step 6 completes.
    """
    stmt = (
        select(Match)
        .where(Match.id == match_id)
        .options(selectinload(Match.tournament))
        .with_for_update()
    )
    match = (await session.execute(stmt)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )

    if not match.tournament.veto_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Map veto is disabled for this tournament.",
        )

    if match.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot submit map veto for a completed match.",
        )

    if match.status in {"paused", "cancelled"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot submit map veto while match is '{match.status}'.",
        )

    if match.team_a_id is None or match.team_b_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Map veto requires both match teams to be assigned.",
        )

    sequence = SEQUENCES_BY_BEST_OF.get(match.best_of)
    if sequence is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported best_of format: {match.best_of}. Expected 1 or 3.",
        )

    map_pool: list[str] = match.tournament.map_pool
    if len(map_pool) != len(sequence):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Map veto requires a {len(sequence)}-map pool; tournament has {len(map_pool)}.",
        )

    existing_stmt = (
        select(MapVeto)
        .where(MapVeto.match_id == match.id)
        .order_by(MapVeto.step_order)
    )
    existing_vetoes = list((await session.execute(existing_stmt)).scalars().all())

    if len(existing_vetoes) >= len(sequence):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Map veto sequence is already completed.",
        )

    step_order = len(existing_vetoes) + 1
    expected_slot, expected_action = sequence[step_order - 1]
    expected_team_id = match.team_a_id if expected_slot == "A" else match.team_b_id

    if team_id != expected_team_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Out-of-turn veto submission; expected team {expected_team_id} for step {step_order}.",
        )

    if action is not None and action != expected_action:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid action '{action}' for step {step_order}; expected '{expected_action}'.",
        )

    if map_name not in map_pool:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Map '{map_name}' is not in the tournament map pool.",
        )

    used_maps = {v.map_name for v in existing_vetoes}
    if map_name in used_maps:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Map '{map_name}' has already been used in this veto sequence.",
        )

    try:
        veto_entry = MapVeto(
            match_id=match.id,
            step_order=step_order,
            team_id=team_id,
            action=expected_action,
            map_name=map_name,
        )
        session.add(veto_entry)
        recorded_steps: list[MapVeto] = [veto_entry]
        veto_complete = False

        if step_order == len(sequence) - 1:
            used_maps.add(map_name)
            remaining_maps = [m for m in map_pool if m not in used_maps]
            if len(remaining_maps) != 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Unable to determine unique decider map from tournament map pool.",
                )
            decider_entry = MapVeto(
                match_id=match.id,
                step_order=len(sequence),
                team_id=None,
                action="decider",
                map_name=remaining_maps[0],
            )
            session.add(decider_entry)
            recorded_steps.append(decider_entry)
            veto_complete = True

        if match.status in {"pending", "scheduled"}:
            match.status = "in_progress"

        await session.commit()
        for step in recorded_steps:
            await session.refresh(step)
    except Exception:
        await session.rollback()
        raise

    return match, recorded_steps, veto_complete
