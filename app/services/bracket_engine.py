import math
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.match import Match, MatchEvent
from app.models.tournament import Team, Tournament

ALLOWED_MATCH_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"live", "cancelled"}),
    "scheduled": frozenset({"live", "cancelled"}),
    "in_progress": frozenset({"paused", "cancelled"}),
    "live": frozenset({"paused", "cancelled"}),
    "paused": frozenset({"live", "cancelled"}),
    "completed": frozenset(),
    "cancelled": frozenset(),
}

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


async def _resolve_downstream_slot(
    session: AsyncSession,
    match: Match,
) -> Literal["team_a_id", "team_b_id"]:
    """Resolve which slot (`team_a_id` or `team_b_id`) a feeder match fills in `next_match`."""
    if match.next_match_id is None:
        raise ValueError("Cannot resolve downstream slot when next_match_id is None.")

    feeders_stmt = (
        select(Match.id)
        .where(
            Match.tournament_id == match.tournament_id,
            Match.next_match_id == match.next_match_id,
        )
        .order_by(Match.round_number.asc(), Match.match_number.asc(), Match.id.asc())
    )
    feeder_ids = list((await session.execute(feeders_stmt)).scalars().all())

    if len(feeder_ids) > 2:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Invalid bracket topology: more than two feeder matches target "
                "the same downstream match."
            ),
        )
    if len(feeder_ids) == 2 and match.id in feeder_ids:
        return "team_a_id" if feeder_ids.index(match.id) == 0 else "team_b_id"
    return "team_a_id" if match.match_number % 2 == 1 else "team_b_id"


async def complete_match(
    session: AsyncSession,
    match_id: UUID,
    winner_id: UUID,
    score_a: int | None = None,
    score_b: int | None = None,
) -> tuple[Match, UUID | None, Literal["team_a_id", "team_b_id"] | None]:
    """Atomically finalize a match winner and advance them into the next bracket slot."""
    try:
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

        if match.status in {"paused", "cancelled"}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cannot complete match while status is '{match.status}'.",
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

        advanced_slot: Literal["team_a_id", "team_b_id"] | None = None
        advanced_to_match_id = match.next_match_id
        next_match: Match | None = None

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

            advanced_slot = await _resolve_downstream_slot(session=session, match=match)
            existing_occupant = getattr(next_match, advanced_slot)
            if existing_occupant is not None and existing_occupant != winner_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Downstream bracket slot '{advanced_slot}' is already occupied "
                        "by another team."
                    ),
                )

        match.status = "completed"
        match.winner_id = winner_id
        match.completed_at = datetime.now(UTC)
        if score_a is not None:
            match.score_a = score_a
        if score_b is not None:
            match.score_b = score_b

        if next_match is not None and advanced_slot is not None:
            setattr(next_match, advanced_slot, winner_id)
        else:
            match.tournament.status = "completed"

        await session.commit()
        await session.refresh(match)
        return match, advanced_to_match_id, advanced_slot
    except Exception:
        await session.rollback()
        raise


async def get_match_with_details(
    session: AsyncSession,
    match_id: UUID,
) -> Match:
    """Fetch a match with tournament, teams, vetoes, and chronological events eager-loaded."""
    stmt = (
        select(Match)
        .where(Match.id == match_id)
        .options(
            selectinload(Match.tournament),
            selectinload(Match.team_a),
            selectinload(Match.team_b),
            selectinload(Match.vetoes),
            selectinload(Match.events),
        )
    )
    match = (await session.execute(stmt)).scalar_one_or_none()
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Match {match_id} not found.",
        )
    return match


async def transition_match_status(
    session: AsyncSession,
    match_id: UUID,
    target_status: Literal["live", "paused", "completed", "cancelled"],
    reason: str | None = None,
    actor_label: str | None = None,
) -> tuple[Match, str, MatchEvent]:
    """Validate and apply an H2H match lifecycle transition atomically."""
    if target_status == "completed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Use POST /api/v1/matches/{match_id}/complete to complete a match.",
        )

    try:
        stmt = (
            select(Match)
            .where(Match.id == match_id)
            .options(
                selectinload(Match.tournament),
                selectinload(Match.team_a),
                selectinload(Match.team_b),
                selectinload(Match.vetoes),
                selectinload(Match.events),
            )
            .with_for_update()
        )
        match = (await session.execute(stmt)).scalar_one_or_none()
        if match is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Match {match_id} not found.",
            )

        previous_status = match.status
        allowed_targets = ALLOWED_MATCH_STATUS_TRANSITIONS.get(previous_status, frozenset())
        if target_status not in allowed_targets:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Invalid lifecycle transition from '{previous_status}' to '{target_status}'."
                ),
            )

        changed_at = datetime.now(UTC)
        match.status = target_status
        audit_event = MatchEvent(
            match_id=match.id,
            game_number=1,
            event_type="status_change",
            payload={
                "previous_status": previous_status,
                "new_status": target_status,
                "reason": reason,
                "actor_label": actor_label,
                "changed_at": changed_at.isoformat(),
            },
            created_at=changed_at,
        )
        session.add(audit_event)
        await session.commit()

        refreshed_match = await get_match_with_details(session=session, match_id=match.id)
        await session.refresh(audit_event)
        return refreshed_match, previous_status, audit_event
    except Exception:
        await session.rollback()
        raise


def _validate_corrected_scores(
    match: Match,
    winner_id: UUID,
    score_a: int,
    score_b: int,
) -> None:
    """Validate score consistency against winner_id and match best-of format."""
    winner_score = score_a if winner_id == match.team_a_id else score_b
    loser_score = score_b if winner_id == match.team_a_id else score_a

    if winner_score <= loser_score:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Winner score must be strictly greater than loser score.",
        )

    is_single_match_fifa = match.tournament.game_title == "fifa" and match.best_of == 1
    if not is_single_match_fifa:
        wins_needed = (match.best_of // 2) + 1
        if (
            winner_score != wins_needed
            or loser_score >= wins_needed
            or (score_a + score_b) > match.best_of
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Scoreline {score_a}-{score_b} is inconsistent with best-of-{match.best_of}."
                ),
            )


async def correct_match_result(
    session: AsyncSession,
    match_id: UUID,
    winner_id: UUID,
    score_a: int,
    score_b: int,
    reason: str,
    actor_label: str | None = None,
) -> tuple[Match, MatchEvent, bool]:
    """Atomically correct a completed H2H match result with downstream bracket safety."""
    try:
        stmt = (
            select(Match)
            .where(Match.id == match_id)
            .options(
                selectinload(Match.tournament),
                selectinload(Match.team_a),
                selectinload(Match.team_b),
                selectinload(Match.vetoes),
                selectinload(Match.events),
            )
            .with_for_update()
        )
        match = (await session.execute(stmt)).scalar_one_or_none()
        if match is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Match {match_id} not found.",
            )

        if match.status != "completed":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Only completed matches can be corrected; current status is '{match.status}'.",
            )

        if match.team_a_id is None or match.team_b_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Match must have both participating teams assigned.",
            )

        if winner_id not in (match.team_a_id, match.team_b_id):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="winner_id must be either team_a_id or team_b_id.",
            )

        _validate_corrected_scores(
            match=match,
            winner_id=winner_id,
            score_a=score_a,
            score_b=score_b,
        )

        previous_winner_id = match.winner_id
        previous_score_a = match.score_a
        previous_score_b = match.score_b
        next_match_updated = False

        if winner_id != previous_winner_id and match.next_match_id is not None:
            next_stmt = (
                select(Match)
                .where(Match.id == match.next_match_id)
                .with_for_update()
            )
            next_match = (await session.execute(next_stmt)).scalar_one_or_none()
            if next_match is None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Linked downstream match no longer exists.",
                )

            if next_match.status not in {"pending", "scheduled"} or next_match.winner_id is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Cannot change winner because downstream match has already started "
                        "or completed."
                    ),
                )

            slot_attr = await _resolve_downstream_slot(session=session, match=match)
            if getattr(next_match, slot_attr) != previous_winner_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Cannot change winner because downstream bracket slot no longer "
                        "contains the previous winner."
                    ),
                )

            setattr(next_match, slot_attr, winner_id)
            next_match_updated = True

        corrected_at = datetime.now(UTC)
        match.winner_id = winner_id
        match.score_a = score_a
        match.score_b = score_b

        audit_event = MatchEvent(
            match_id=match.id,
            game_number=1,
            event_type="result_correction",
            payload={
                "before": {
                    "winner_id": str(previous_winner_id) if previous_winner_id else None,
                    "score_a": previous_score_a,
                    "score_b": previous_score_b,
                    "status": match.status,
                },
                "after": {
                    "winner_id": str(winner_id),
                    "score_a": score_a,
                    "score_b": score_b,
                    "status": match.status,
                },
                "reason": reason,
                "actor_label": actor_label,
                "corrected_at": corrected_at.isoformat(),
                "next_match_updated": next_match_updated,
            },
            created_at=corrected_at,
        )
        session.add(audit_event)
        await session.commit()

        refreshed_match = await get_match_with_details(session=session, match_id=match.id)
        await session.refresh(audit_event)
        return refreshed_match, audit_event, next_match_updated
    except Exception:
        await session.rollback()
        raise
