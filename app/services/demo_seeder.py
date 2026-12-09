from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.presets import get_game_preset
from app.models.tournament import Team, Tournament
from app.schemas.tournament import LobbyResultEntry
from app.services.bracket_engine import complete_match, generate_single_elim_bracket
from app.services.lobby_engine import create_lobby, record_lobby_results


async def _register_teams(
    session: AsyncSession,
    tournament: Tournament,
    roster: list[tuple[str, str, int]],
) -> list[Team]:
    teams: list[Team] = []
    for name, tag, seed in roster:
        team = Team(
            tournament_id=tournament.id,
            name=name,
            tag=tag,
            seed=seed,
        )
        session.add(team)
        teams.append(team)
    await session.commit()
    for team in teams:
        await session.refresh(team)
    return teams


async def seed_all_five_games(session: AsyncSession) -> list[Tournament]:
    """Populate realistic tournaments, participants, and initial results for all 5 games."""
    created: list[Tournament] = []
    now = datetime.now(UTC)

    # 1. CODM (5v5 BO3, Head-to-Head, Veto Enabled)
    codm_preset = get_game_preset("codm")
    codm = Tournament(
        title="CODM Collegiate Championship",
        game="codm",
        game_title="codm",
        format=codm_preset.legacy_format,
        format_type=codm_preset.format_type,
        veto_enabled=codm_preset.veto_enabled,
        status="registration",
        map_pool=list(codm_preset.default_map_pool),
        rules_config=dict(codm_preset.rules_config),
        registration_closes_at=now - timedelta(hours=2),
        starts_at=now - timedelta(hours=1),
    )
    session.add(codm)
    await session.flush()
    await _register_teams(
        session,
        codm,
        [
            ("Apex Predators", "APEX", 1),
            ("Valkyrie Esports", "VLK", 2),
            ("Shadow Syndicate", "SHDW", 3),
            ("Nova Guardians", "NOVA", 4),
            ("Crimson Vanguard", "CRIM", 5),
            ("Phantom Division", "PHNT", 6),
            ("Titan Protocol", "TITN", 7),
            ("Eclipse Gaming", "ECLP", 8),
        ],
    )
    await generate_single_elim_bracket(session, codm.id, best_of=3)
    created.append(codm)

    # 2. BGMI (BR Squads, Placement + 1 pt/kill)
    bgmi_preset = get_game_preset("bgmi")
    bgmi = Tournament(
        title="BGMI Campus Royale Series",
        game="bgmi",
        game_title="bgmi",
        format=bgmi_preset.legacy_format,
        format_type=bgmi_preset.format_type,
        veto_enabled=bgmi_preset.veto_enabled,
        status="registration",
        map_pool=list(bgmi_preset.default_map_pool),
        rules_config=dict(bgmi_preset.rules_config),
        registration_closes_at=now - timedelta(hours=3),
        starts_at=now - timedelta(hours=1, minutes=30),
    )
    session.add(bgmi)
    await session.flush()
    bgmi_teams = await _register_teams(
        session,
        bgmi,
        [
            ("Team Soul", "SOUL", 1),
            ("GodLike Esports", "GODL", 2),
            ("Blind Esports", "BLND", 3),
            ("Entity Gaming", "ENT", 4),
            ("Orangutan", "OG", 5),
            ("Global Esports", "GE", 6),
            ("Revenant", "RNT", 7),
            ("XSpark", "TX", 8),
        ],
    )
    bgmi_l1 = await create_lobby(session, bgmi.id, name="Match 1 — Erangel", map_name="Erangel")
    await record_lobby_results(
        session,
        bgmi_l1.id,
        [
            LobbyResultEntry(team_id=bgmi_teams[0].id, placement=1, kills=11),
            LobbyResultEntry(team_id=bgmi_teams[1].id, placement=2, kills=8),
            LobbyResultEntry(team_id=bgmi_teams[2].id, placement=3, kills=7),
            LobbyResultEntry(team_id=bgmi_teams[3].id, placement=4, kills=5),
            LobbyResultEntry(team_id=bgmi_teams[4].id, placement=5, kills=6),
            LobbyResultEntry(team_id=bgmi_teams[5].id, placement=6, kills=4),
            LobbyResultEntry(team_id=bgmi_teams[6].id, placement=7, kills=2),
            LobbyResultEntry(team_id=bgmi_teams[7].id, placement=8, kills=1),
        ],
    )
    await create_lobby(session, bgmi.id, name="Match 2 — Miramar", map_name="Miramar")
    created.append(bgmi)

    # 3. Free Fire (BR Squads, Booyah +12)
    ff_preset = get_game_preset("free_fire")
    free_fire = Tournament(
        title="Free Fire Booyah Showdown",
        game="free_fire",
        game_title="free_fire",
        format=ff_preset.legacy_format,
        format_type=ff_preset.format_type,
        veto_enabled=ff_preset.veto_enabled,
        status="registration",
        map_pool=list(ff_preset.default_map_pool),
        rules_config=dict(ff_preset.rules_config),
        registration_closes_at=now - timedelta(hours=2, minutes=30),
        starts_at=now - timedelta(minutes=45),
    )
    session.add(free_fire)
    await session.flush()
    ff_teams = await _register_teams(
        session,
        free_fire,
        [
            ("Total Gaming", "TG", 1),
            ("NGX Esports", "NGX", 2),
            ("Pahadi Raiders", "PHD", 3),
            ("Desi Gamers", "DESI", 4),
            ("TSG Army", "TSG", 5),
            ("Vasiyo Esports", "VAS", 6),
            ("Phoenix Squad", "PHX", 7),
            ("Alpha Rush", "ALPH", 8),
        ],
    )
    ff_l1 = await create_lobby(session, free_fire.id, name="Match 1 — Bermuda", map_name="Bermuda")
    await record_lobby_results(
        session,
        ff_l1.id,
        [
            LobbyResultEntry(team_id=ff_teams[1].id, placement=1, kills=10),
            LobbyResultEntry(team_id=ff_teams[0].id, placement=2, kills=9),
            LobbyResultEntry(team_id=ff_teams[3].id, placement=3, kills=6),
            LobbyResultEntry(team_id=ff_teams[2].id, placement=4, kills=5),
            LobbyResultEntry(team_id=ff_teams[4].id, placement=5, kills=4),
            LobbyResultEntry(team_id=ff_teams[5].id, placement=6, kills=3),
            LobbyResultEntry(team_id=ff_teams[6].id, placement=7, kills=2),
            LobbyResultEntry(team_id=ff_teams[7].id, placement=8, kills=2),
        ],
    )
    await create_lobby(session, free_fire.id, name="Match 2 — Purgatory", map_name="Purgatory")
    created.append(free_fire)

    # 4. FIFA / EA FC (1v1 Knockout, Veto Disabled)
    fifa_preset = get_game_preset("fifa")
    fifa = Tournament(
        title="EA FC 26 Ultimate Knockout",
        game="fifa",
        game_title="fifa",
        format=fifa_preset.legacy_format,
        format_type=fifa_preset.format_type,
        veto_enabled=fifa_preset.veto_enabled,
        status="registration",
        map_pool=list(fifa_preset.default_map_pool),
        rules_config=dict(fifa_preset.rules_config),
        registration_closes_at=now + timedelta(hours=2, minutes=15),
        starts_at=now + timedelta(hours=4),
    )
    session.add(fifa)
    await session.flush()
    fifa_teams = await _register_teams(
        session,
        fifa,
        [
            ("TekkzPro", "TEKZ", 1),
            ("AndersV", "ANDR", 2),
            ("NicolasFC", "NICO", 3),
            ("UmutStrike", "UMUT", 4),
        ],
    )
    _, fifa_matches = await generate_single_elim_bracket(session, fifa.id, best_of=1)
    # Complete Semi-final 1 so the Finals slot starts populating
    await complete_match(
        session=session,
        match_id=fifa_matches[0].id,
        winner_id=fifa_teams[0].id,
        score_a=3,
        score_b=1,
    )
    created.append(fifa)

    # 5. Smash Karts (Solo FFA Lobby, 10 solo players)
    sk_preset = get_game_preset("smash_karts")
    smash_karts = Tournament(
        title="Smash Karts Solo FFA Cup",
        game="smash_karts",
        game_title="smash_karts",
        format=sk_preset.legacy_format,
        format_type=sk_preset.format_type,
        veto_enabled=sk_preset.veto_enabled,
        status="registration",
        map_pool=list(sk_preset.default_map_pool),
        rules_config=dict(sk_preset.rules_config),
        registration_closes_at=now - timedelta(minutes=30),
        starts_at=now + timedelta(minutes=45),
    )
    session.add(smash_karts)
    await session.flush()
    sk_players = await _register_teams(
        session,
        smash_karts,
        [
            ("NitroBlaze", "NTR", 1),
            ("KartKing", "KKNG", 2),
            ("DriftQueen", "DRFT", 3),
            ("RocketFox", "RFOX", 4),
            ("TurboToad", "TOAD", 5),
            ("PixelRacer", "PIXL", 6),
            ("BumperAce", "BUMP", 7),
            ("SonicWheel", "SONC", 8),
            ("VortexV8", "VORT", 9),
            ("ApexKart", "AKRT", 10),
        ],
    )
    sk_l1 = await create_lobby(
        session,
        smash_karts.id,
        name="Heat 1 — Smash Island",
        map_name="Smash Island",
    )
    await record_lobby_results(
        session,
        sk_l1.id,
        [
            LobbyResultEntry(team_id=sk_players[0].id, placement=1, kills=9),
            LobbyResultEntry(team_id=sk_players[1].id, placement=2, kills=7),
            LobbyResultEntry(team_id=sk_players[2].id, placement=3, kills=6),
            LobbyResultEntry(team_id=sk_players[3].id, placement=4, kills=5),
            LobbyResultEntry(team_id=sk_players[4].id, placement=5, kills=4),
            LobbyResultEntry(team_id=sk_players[5].id, placement=6, kills=4),
            LobbyResultEntry(team_id=sk_players[6].id, placement=7, kills=3),
            LobbyResultEntry(team_id=sk_players[7].id, placement=8, kills=2),
            LobbyResultEntry(team_id=sk_players[8].id, placement=9, kills=2),
            LobbyResultEntry(team_id=sk_players[9].id, placement=10, kills=1),
        ],
    )
    await create_lobby(
        session,
        smash_karts.id,
        name="Heat 2 — Lava Pit",
        map_name="Lava Pit",
    )
    created.append(smash_karts)

    return created
