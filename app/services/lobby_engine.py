from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.lobby import Lobby, LobbyStanding
from app.models.tournament import Team, Tournament
from app.schemas.lobby import (
    CumulativeStandingRead,
    LobbyRead,
    LobbyResultEntry,
    LobbyStandingRead,
)

LOBBY_FORMATS = frozenset({"battle_royale", "ffa_lobby"})


def calculate_lobby_points(
    placement: int,
    kills: int,
    rules_config: dict,
) -> tuple[int, int, int, int]:
    """Compute (placement_points, kill_points, wins, total_points) from rules_config."""
    placement_map = rules_config.get("placement_points", {})
    raw_place = placement_map.get(str(placement), placement_map.get(placement, 0))
    placement_points = int(raw_place)
    kill_multiplier = int(rules_config.get("kill_points", 1))
    kill_points = kills * kill_multiplier
    wins = 1 if placement == 1 else 0
    total_points = placement_points + kill_points
    return placement_points, kill_points, wins, total_points


def build_lobby_read(lobby: Lobby, teams_by_id: dict[UUID, Team]) -> LobbyRead:
    """Serialize a Lobby and its sorted LobbyStanding rows with team metadata."""
    result_reads = []
    for row in sorted(lobby.results, key=lambda r: r.placement):
        team = teams_by_id.get(row.team_id)
        result_reads.append(
            LobbyStandingRead(
                id=row.id,
                lobby_id=row.lobby_id,
                tournament_id=row.tournament_id,
                team_id=row.team_id,
                team_name=team.name if team else "",
                team_tag=team.tag if team else "",
                placement=row.placement,
                kills=row.kills,
                placement_points=row.placement_points,
                kill_points=row.kill_points,
                wins=row.wins,
                total_points=row.total_points,
                created_at=row.created_at,
            )
        )

    return LobbyRead(
        id=lobby.id,
        tournament_id=lobby.tournament_id,
        lobby_number=lobby.lobby_number,
        name=lobby.name,
        map_name=lobby.map_name,
        status=lobby.status,
        created_at=lobby.created_at,
        completed_at=lobby.completed_at,
        results=result_reads,
    )


def compute_cumulative_standings(
    teams: list[Team],
    standings_rows: list[LobbyStanding],
) -> list[CumulativeStandingRead]:
    """Aggregate cumulative BR/FFA standings sorted by total_points, wins, kills."""
    aggregates: dict[UUID, dict[str, int]] = {
        team.id: {
            "matches_played": 0,
            "wins": 0,
            "placement_points": 0,
            "kills": 0,
            "kill_points": 0,
            "total_points": 0,
        }
        for team in teams
    }

    for row in standings_rows:
        bucket = aggregates.get(row.team_id)
        if bucket is None:
            continue
        bucket["matches_played"] += 1
        bucket["wins"] += row.wins
        bucket["placement_points"] += row.placement_points
        bucket["kills"] += row.kills
        bucket["kill_points"] += row.kill_points
        bucket["total_points"] += row.total_points

    sorted_teams = sorted(
        teams,
        key=lambda t: (
            -aggregates[t.id]["total_points"],
            -aggregates[t.id]["wins"],
            -aggregates[t.id]["kills"],
            t.seed,
        ),
    )

    return [
        CumulativeStandingRead(
            rank=idx,
            team_id=team.id,
            team_name=team.name,
            team_tag=team.tag,
            seed=team.seed,
            matches_played=aggregates[team.id]["matches_played"],
            wins=aggregates[team.id]["wins"],
            placement_points=aggregates[team.id]["placement_points"],
            kills=aggregates[team.id]["kills"],
            kill_points=aggregates[team.id]["kill_points"],
            total_points=aggregates[team.id]["total_points"],
        )
        for idx, team in enumerate(sorted_teams, start=1)
    ]


async def create_lobby(
    session: AsyncSession,
    tournament_id: UUID,
    name: str | None = None,
    lobby_number: int | None = None,
    map_name: str | None = None,
) -> Lobby:
    """Create a Battle Royale or Solo FFA lobby for a tournament."""
    stmt = select(Tournament).where(Tournament.id == tournament_id)
    tournament = (await session.execute(stmt)).scalar_one_or_none()
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    if tournament.format_type not in LOBBY_FORMATS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Lobbies are only supported for battle_royale or ffa_lobby tournaments; "
                f"got '{tournament.format_type}'."
            ),
        )

    existing_stmt = select(Lobby.lobby_number).where(Lobby.tournament_id == tournament_id)
    existing_numbers = list((await session.execute(existing_stmt)).scalars().all())
    resolved_number = lobby_number or (max(existing_numbers, default=0) + 1)
    if resolved_number in existing_numbers:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Lobby #{resolved_number} already exists in tournament {tournament_id}.",
        )

    resolved_map = map_name
    if resolved_map is None and tournament.map_pool:
        resolved_map = tournament.map_pool[(resolved_number - 1) % len(tournament.map_pool)]

    resolved_name = name or (
        f"Match {resolved_number} — {resolved_map}"
        if resolved_map
        else f"Lobby #{resolved_number}"
    )

    lobby = Lobby(
        tournament_id=tournament.id,
        lobby_number=resolved_number,
        name=resolved_name,
        map_name=resolved_map,
        status="pending",
    )
    session.add(lobby)
    if tournament.status == "registration":
        tournament.status = "active"

    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Lobby #{resolved_number} already exists in tournament {tournament_id}.",
        ) from exc

    stmt_reload = (
        select(Lobby)
        .where(Lobby.id == lobby.id)
        .options(selectinload(Lobby.results))
    )
    return (await session.execute(stmt_reload)).scalar_one()


async def record_lobby_results(
    session: AsyncSession,
    lobby_id: UUID,
    results: list[LobbyResultEntry],
) -> tuple[Tournament, Lobby, list[CumulativeStandingRead]]:
    """Record or update placements and kills for a lobby and recompute standings."""
    stmt = (
        select(Lobby)
        .where(Lobby.id == lobby_id)
        .options(selectinload(Lobby.tournament))
        .with_for_update()
    )
    lobby = (await session.execute(stmt)).scalar_one_or_none()
    if lobby is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Lobby {lobby_id} not found.",
        )

    tournament = lobby.tournament
    if tournament.format_type not in LOBBY_FORMATS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Results submission is only valid for battle_royale or ffa_lobby tournaments.",
        )

    max_players = tournament.rules_config.get("max_players")
    if isinstance(max_players, int) and len(results) > max_players:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Lobby exceeds maximum participant count ({max_players}).",
        )

    seen_teams: set[UUID] = set()
    seen_placements: set[int] = set()
    for entry in results:
        if entry.team_id in seen_teams:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Duplicate team_id {entry.team_id} in lobby results.",
            )
        if entry.placement in seen_placements:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Duplicate placement detected: each team must have a unique finishing position",
            )
        seen_teams.add(entry.team_id)
        seen_placements.add(entry.placement)

    expected_placements = set(range(1, len(results) + 1))
    if seen_placements != expected_placements:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Placements must cover 1 through {len(results)} with no duplicates or gaps.",
        )

    teams_stmt = (
        select(Team)
        .where(Team.tournament_id == tournament.id)
        .order_by(Team.seed)
    )
    teams = list((await session.execute(teams_stmt)).scalars().all())
    teams_by_id = {t.id: t for t in teams}

    for entry in results:
        if entry.team_id not in teams_by_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Participant {entry.team_id} is not registered in tournament {tournament.id}.",
            )

    # Replace any existing results so POCs can safely re-submit/edit a completed lobby.
    await session.execute(delete(LobbyStanding).where(LobbyStanding.lobby_id == lobby.id))
    await session.flush()

    for entry in results:
        place_pts, kill_pts, wins, total_pts = calculate_lobby_points(
            placement=entry.placement,
            kills=entry.kills,
            rules_config=tournament.rules_config,
        )
        standing = LobbyStanding(
            lobby_id=lobby.id,
            tournament_id=tournament.id,
            team_id=entry.team_id,
            placement=entry.placement,
            kills=entry.kills,
            placement_points=place_pts,
            kill_points=kill_pts,
            wins=wins,
            total_points=total_pts,
        )
        session.add(standing)

    lobby.status = "completed"
    lobby.completed_at = datetime.now(UTC)
    if tournament.status == "registration":
        tournament.status = "active"

    await session.commit()

    lobby_reload = (
        select(Lobby)
        .where(Lobby.id == lobby.id)
        .options(selectinload(Lobby.results))
    )
    refreshed_lobby = (await session.execute(lobby_reload)).scalar_one()

    all_standings_stmt = select(LobbyStanding).where(
        LobbyStanding.tournament_id == tournament.id
    )
    all_rows = list((await session.execute(all_standings_stmt)).scalars().all())
    cumulative = compute_cumulative_standings(teams, all_rows)
    return tournament, refreshed_lobby, cumulative


async def get_tournament_standings(
    session: AsyncSession,
    tournament_id: UUID,
) -> list[CumulativeStandingRead]:
    """Fetch cumulative Battle Royale / FFA standings for a tournament."""
    teams_stmt = (
        select(Team)
        .where(Team.tournament_id == tournament_id)
        .order_by(Team.seed)
    )
    teams = list((await session.execute(teams_stmt)).scalars().all())
    rows_stmt = select(LobbyStanding).where(LobbyStanding.tournament_id == tournament_id)
    rows = list((await session.execute(rows_stmt)).scalars().all())
    return compute_cumulative_standings(teams, rows)


async def get_tournament_lobbies(
    session: AsyncSession,
    tournament_id: UUID,
) -> list[LobbyRead]:
    """Fetch all lobbies for a tournament ordered by lobby_number with team breakdowns."""
    tournament = await session.get(Tournament, tournament_id)
    if tournament is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tournament {tournament_id} not found.",
        )

    teams_stmt = select(Team).where(Team.tournament_id == tournament_id)
    teams = list((await session.execute(teams_stmt)).scalars().all())
    teams_by_id = {team.id: team for team in teams}

    lobbies_stmt = (
        select(Lobby)
        .where(Lobby.tournament_id == tournament_id)
        .options(selectinload(Lobby.results))
        .order_by(Lobby.lobby_number.asc())
    )
    lobbies = list((await session.execute(lobbies_stmt)).scalars().all())
    return [build_lobby_read(lobby, teams_by_id) for lobby in lobbies]
