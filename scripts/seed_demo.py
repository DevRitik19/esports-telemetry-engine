"""Populate sample tournaments for all 5 games: CODM, BGMI, Free Fire, FIFA, and Smash Karts."""

import asyncio
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.session import AsyncSessionLocal
from app.services.demo_seeder import seed_all_five_games


async def seed_demo_hub() -> None:
    """Create all 5 multi-game tournaments with rosters and initial results."""
    async with AsyncSessionLocal() as session:
        tournaments = await seed_all_five_games(session)
        print("Seeded 5-game Multi-Game Esports Hub:")
        for tournament in tournaments:
            print(
                f"  - [{tournament.game_title.upper()}] {tournament.title} "
                f"(format={tournament.format_type}, veto={tournament.veto_enabled}, "
                f"id={tournament.id})"
            )


if __name__ == "__main__":
    asyncio.run(seed_demo_hub())
