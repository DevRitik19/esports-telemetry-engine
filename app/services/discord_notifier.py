import logging
from datetime import UTC, datetime
from typing import Any

import httpx

logger = logging.getLogger(__name__)


async def _post_discord_embed(webhook_url: str, embed: dict[str, Any]) -> None:
    """Send a Discord webhook embed without propagating delivery failures."""
    payload = {"embeds": [embed]}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.post(webhook_url, json=payload)
            response.raise_for_status()
    except (httpx.HTTPError, OSError, RuntimeError) as exc:
        logger.warning("Failed to deliver Discord webhook notification: %s", exc)


async def send_bracket_generated_notification(
    webhook_url: str | None,
    tournament_title: str,
    game: str,
    team_count: int,
    total_matches: int,
) -> None:
    """Notify Discord when a tournament bracket goes live."""
    if not webhook_url:
        return

    embed = {
        "title": f"Bracket Live: {tournament_title}",
        "description": f"Single-elimination bracket generated for **{team_count}** teams.",
        "color": 0x3B82F6,
        "fields": [
            {"name": "Game", "value": game.upper(), "inline": True},
            {"name": "Teams", "value": str(team_count), "inline": True},
            {"name": "Total Matches", "value": str(total_matches), "inline": True},
        ],
        "timestamp": datetime.now(UTC).isoformat(),
    }
    await _post_discord_embed(webhook_url, embed)


async def send_match_completed_notification(
    webhook_url: str | None,
    tournament_title: str,
    round_number: int,
    match_number: int,
    team_a_label: str,
    team_b_label: str,
    score_a: int,
    score_b: int,
    winner_label: str,
) -> None:
    """Notify Discord when a match finishes and a winner advances."""
    if not webhook_url:
        return

    embed = {
        "title": f"Match Completed: {tournament_title}",
        "description": f"Round {round_number} Match #{match_number} has concluded.",
        "color": 0x10B981,
        "fields": [
            {
                "name": "Scoreline",
                "value": f"**{team_a_label}** `{score_a} - {score_b}` **{team_b_label}**",
                "inline": False,
            },
            {"name": "Winner", "value": f"**{winner_label}**", "inline": True},
        ],
        "timestamp": datetime.now(UTC).isoformat(),
    }
    await _post_discord_embed(webhook_url, embed)
