"""Populate a sample 8-team CODM tournament with a generated BO3 bracket."""

import asyncio
import sys
from pathlib import Path

# Allow running directly as `python scripts/seed_demo.py` from repo root.
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.session import AsyncSessionLocal
from app.models.tournament import Team, Tournament
from app.services.bracket_engine import generate_single_elim_bracket

CODM_MAP_POOL = [
    "Summit",
    "Hacienda",
    "Apocalypse",
    "Firing Range",
    "Coastal",
    "Raid",
    "Standoff",
]

DEMO_TEAMS = [
    ("Apex Predators", "APEX", 1),
    ("Valkyrie Esports", "VLK", 2),
    ("Shadow Syndicate", "SHDW", 3),
    ("Nova Guardians", "NOVA", 4),
    ("Crimson Vanguard", "CRIM", 5),
    ("Phantom Division", "PHNT", 6),
    ("Titan Protocol", "TITN", 7),
    ("Eclipse Gaming", "ECLP", 8),
]


async def seed_demo_tournament() -> None:
    """Create an 8-team CODM tournament and generate its single-elimination bracket."""
    async with AsyncSessionLocal() as session:
        tournament = Tournament(
            title="CODM Collegiate Championship 2026",
            game="codm",
            format="single_elim",
            status="registration",
            map_pool=CODM_MAP_POOL,
        )
        session.add(tournament)
        await session.flush()

        teams: list[Team] = []
        for name, tag, seed in DEMO_TEAMS:
            team = Team(
                tournament_id=tournament.id,
                name=name,
                tag=tag,
                seed=seed,
            )
            session.add(team)
            teams.append(team)

        await session.commit()

        _, matches = await generate_single_elim_bracket(
            session=session,
            tournament_id=tournament.id,
            best_of=3,
        )

        team_by_id = {t.id: t for t in teams}
        print(f"Seeded tournament: {tournament.title}")
        print(f"Tournament ID    : {tournament.id}")
        print(f"Map Pool         : {', '.join(CODM_MAP_POOL)}")
        print("\nGenerated Bracket Matches:")
        for match in matches:
            team_a = team_by_id[match.team_a_id].tag if match.team_a_id else "TBD"
            team_b = team_by_id[match.team_b_id].tag if match.team_b_id else "TBD"
            print(
                f"  R{match.round_number} M{match.match_number} "
                f"(BO{match.best_of}) [{team_a} vs {team_b}] -> match_id={match.id}"
            )


if __name__ == "__main__":
    asyncio.run(seed_demo_tournament())
