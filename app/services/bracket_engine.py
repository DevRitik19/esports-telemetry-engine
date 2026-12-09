import math
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.match import Match
from app.models.tournament import Team, Tournament

SUPPORTED_TEAM_COUNTS = frozenset({4, 8, 16})


def compute_seeded_pairings(num_teams: int) -> list[tuple[int, int]]:
    """Compute standard competitive Round 1 seed pairings for power-of-2 brackets.

    For 8 teams this produces: [(1, 8), (4, 5), (2, 7), (3, 6)].
    """
    if num_teams not in SUPPORTED_TEAM_COUNTS:
        raise ValueError(f"Unsupported team count {num_teams}; expected one of {sorted(SUPPORTED_TEAM_COUNTS)}.")

    slots = [1]
    current_size = 1
    while current_size < num_teams:
        current_size *= 2
        slots = [seed for s in slots for seed in (s, current_size + 1 - s)]

    return [(slots[i], slots[i + 1]) for i in range(0, len(slots), 2)]


async def generate_single_elim_bracket(
    session: AsyncSession,
    tournament_id: UUID,
    best_of: int = 3,
) -> tuple[Tournament, list[Match]]:
    """Generate a complete single-elimination binary match tree for a tournament."""
    stmt = (
        select(Tournament)
        .where(Tournament.id == tournament_id)
        .options(selectinload(Tournament.teams), selectinload(Tournament.matches))
    )
    tournament = (await session.execute(stmt)).scalar_one_or_none()
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    if tournament.format_type != "head_to_head":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Bracket generation is only supported for head_to_head tournaments; "
                f"got '{tournament.format_type}'."
            ),
        )

    if tournament.matches or tournament.status != "registration":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bracket has already been generated for this tournament.",
        )

    teams: list[Team] = sorted(tournament.teams, key=lambda t: t.seed)
    num_teams = len(teams)
    if num_teams not in SUPPORTED_TEAM_COUNTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Single-elimination bracket generation requires 4, 8, or 16 teams; "
                f"found {num_teams}."
            ),
        )

    total_rounds = int(math.log2(num_teams))
    pairings = compute_seeded_pairings(num_teams)

    # Build rounds from Finals down to Round 1 so parent next_match_id targets exist first.
    matches_by_round: dict[int, list[Match]] = {}
    for round_number in range(total_rounds, 0, -1):
        matches_in_round = 2 ** (total_rounds - round_number)
        round_matches: list[Match] = []
        next_round_matches = matches_by_round.get(round_number + 1)

        for match_number in range(1, matches_in_round + 1):
            next_match_id: UUID | None = None
            if next_round_matches is not None:
                parent_index = (match_number - 1) // 2
                next_match_id = next_round_matches[parent_index].id

            team_a_id: UUID | None = None
            team_b_id: UUID | None = None
            if round_number == 1:
                seed_a, seed_b = pairings[match_number - 1]
                team_a_id = teams[seed_a - 1].id
                team_b_id = teams[seed_b - 1].id

            match = Match(
                id=uuid4(),
                tournament_id=tournament.id,
                round_number=round_number,
                match_number=match_number,
                best_of=best_of,
                status="pending",
                team_a_id=team_a_id,
                team_b_id=team_b_id,
                next_match_id=next_match_id,
            )
            round_matches.append(match)
            session.add(match)

        matches_by_round[round_number] = round_matches

    tournament.status = "active"
    await session.commit()

    ordered_stmt = (
        select(Match)
        .where(Match.tournament_id == tournament.id)
        .options(selectinload(Match.vetoes))
        .order_by(Match.round_number, Match.match_number)
    )
    created_matches = list((await session.execute(ordered_stmt)).scalars().all())
    return tournament, created_matches


async def complete_match(
    session: AsyncSession,
    match_id: UUID,
    winner_id: UUID,
    score_a: int | None = None,
    score_b: int | None = None,
) -> tuple[Match, UUID | None, Literal["team_a_id", "team_b_id"] | None]:
    """Atomically finalize a match winner and advance them into the next bracket slot."""
    stmt = (
        select(Match)
        .where(Match.id == match_id)
        .options(
            selectinload(Match.vetoes),
            selectinload(Match.tournament),
            selectinload(Match.team_a),
            selectinload(Match.team_b),
        )
        .with_for_update()
    )
    match = (await session.execute(stmt)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )

    if match.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Match has already been completed.",
        )

    if match.team_a_id is None or match.team_b_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Match cannot be completed until both teams are assigned.",
        )

    if winner_id not in (match.team_a_id, match.team_b_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="winner_id must be either team_a_id or team_b_id.",
        )

    match.status = "completed"
    match.winner_id = winner_id
    match.completed_at = datetime.now(UTC)
    if score_a is not None:
        match.score_a = score_a
    if score_b is not None:
        match.score_b = score_b

    advanced_slot: Literal["team_a_id", "team_b_id"] | None = None
    advanced_to_match_id = match.next_match_id

    if advanced_to_match_id is not None:
        next_stmt = (
            select(Match)
            .where(Match.id == advanced_to_match_id)
            .with_for_update()
        )
        next_match = (await session.execute(next_stmt)).scalar_one_or_none()
        if next_match is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Linked next_match_id does not exist.",
            )

        if match.match_number % 2 == 1:
            next_match.team_a_id = winner_id
            advanced_slot = "team_a_id"
        else:
            next_match.team_b_id = winner_id
            advanced_slot = "team_b_id"
    else:
        match.tournament.status = "completed"

    await session.commit()
    await session.refresh(match)
    return match, advanced_to_match_id, advanced_slot
