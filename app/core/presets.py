from dataclasses import dataclass
from typing import Any, Literal

GameTitle = Literal["codm", "bgmi", "free_fire", "fifa", "smash_karts"]
FormatType = Literal["head_to_head", "battle_royale", "ffa_lobby"]


@dataclass(frozen=True)
class GamePreset:
    """Default rules, format, and map pool for a supported esports title."""

    game_title: GameTitle
    display_name: str
    format_type: FormatType
    legacy_format: str
    format_label: str
    veto_enabled: bool
    default_map_pool: list[str]
    rules_config: dict[str, Any]


GAME_PRESETS: dict[str, GamePreset] = {
    "codm": GamePreset(
        game_title="codm",
        display_name="Call of Duty: Mobile",
        format_type="head_to_head",
        legacy_format="single_elim",
        format_label="5v5 BO3",
        veto_enabled=True,
        default_map_pool=[
            "Summit",
            "Hacienda",
            "Apocalypse",
            "Firing Range",
            "Coastal",
            "Raid",
            "Standoff",
        ],
        rules_config={
            "label": "5v5 BO3",
            "best_of_options": [1, 3, 5],
            "modes": ["Hardpoint", "Search & Destroy", "Control"],
        },
    ),
    "fifa": GamePreset(
        game_title="fifa",
        display_name="FIFA / EA FC",
        format_type="head_to_head",
        legacy_format="single_elim",
        format_label="1v1 Knockout",
        veto_enabled=False,
        default_map_pool=[],
        rules_config={
            "label": "1v1 Knockout",
            "best_of_options": [1, 3],
            "half_length_minutes": 6,
        },
    ),
    "bgmi": GamePreset(
        game_title="bgmi",
        display_name="BGMI",
        format_type="battle_royale",
        legacy_format="battle_royale",
        format_label="BR Squads",
        veto_enabled=False,
        default_map_pool=["Erangel", "Miramar", "Sanhok", "Vikendi"],
        rules_config={
            "label": "BR Squads",
            "win_label": "WWCD",
            "kill_points": 1,
            "placement_points": {
                "1": 10,
                "2": 6,
                "3": 5,
                "4": 4,
                "5": 3,
                "6": 2,
                "7": 1,
                "8": 1,
            },
        },
    ),
    "free_fire": GamePreset(
        game_title="free_fire",
        display_name="Free Fire",
        format_type="battle_royale",
        legacy_format="battle_royale",
        format_label="BR Squads",
        veto_enabled=False,
        default_map_pool=["Bermuda", "Purgatory", "Kalahari", "Alpine"],
        rules_config={
            "label": "BR Squads",
            "win_label": "Booyah",
            "kill_points": 1,
            "placement_points": {
                "1": 12,
                "2": 9,
                "3": 8,
                "4": 7,
                "5": 6,
                "6": 5,
                "7": 4,
                "8": 3,
                "9": 2,
                "10": 1,
            },
        },
    ),
    "smash_karts": GamePreset(
        game_title="smash_karts",
        display_name="Smash Karts",
        format_type="ffa_lobby",
        legacy_format="ffa_lobby",
        format_label="Solo FFA",
        veto_enabled=False,
        default_map_pool=["Smash Island", "Lava Pit", "Sky Arena", "Graveyard"],
        rules_config={
            "label": "Solo FFA",
            "win_label": "Wins",
            "min_players": 8,
            "max_players": 12,
            "kill_points": 1,
            "placement_points": {
                "1": 10,
                "2": 7,
                "3": 5,
                "4": 4,
                "5": 3,
                "6": 2,
                "7": 1,
                "8": 1,
            },
        },
    ),
}


def get_game_preset(game_title: str) -> GamePreset:
    """Return the preset for a game title, falling back to CODM-compatible H2H defaults."""
    return GAME_PRESETS.get(
        game_title.lower(),
        GamePreset(
            game_title="codm",
            display_name=game_title.upper(),
            format_type="head_to_head",
            legacy_format="single_elim",
            format_label="Knockout",
            veto_enabled=False,
            default_map_pool=[],
            rules_config={"label": "Knockout"},
        ),
    )
