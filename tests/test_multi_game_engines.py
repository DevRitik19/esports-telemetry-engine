import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from starlette.testclient import TestClient

from app.core.config import Settings


def test_database_url_normalization():
    pg_legacy = Settings(DATABASE_URL="postgres://user:pass@host:5432/db")
    assert pg_legacy.DATABASE_URL == "postgresql+asyncpg://user:pass@host:5432/db"

    pg_standard = Settings(DATABASE_URL="postgresql://user:pass@host:5432/db")
    assert pg_standard.DATABASE_URL == "postgresql+asyncpg://user:pass@host:5432/db"

    pg_async = Settings(DATABASE_URL="postgresql+asyncpg://user:pass@host:5432/db")
    assert pg_async.DATABASE_URL == "postgresql+asyncpg://user:pass@host:5432/db"


def test_admin_key_protects_write_endpoints_while_reads_remain_public(test_app, admin_headers):
    with TestClient(test_app) as client:
        # Public GET endpoints succeed without X-Admin-Key
        assert client.get("/").status_code == 200
        assert client.get("/health").status_code == 200
        assert client.get("/api/v1/tournaments").status_code == 200

        # Unauthenticated / wrong-key POST requests return 401
        assert client.post("/api/v1/demo/seed").status_code == 401
        assert (
            client.post(
                "/api/v1/demo/seed",
                headers={"X-Admin-Key": "wrong-key"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/v1/tournaments",
                json={"title": "Unauth Cup", "game_title": "codm"},
            ).status_code
            == 401
        )
        assert client.post("/api/v1/admin/verify").status_code == 401

        # Valid X-Admin-Key succeeds
        verify_ok = client.post("/api/v1/admin/verify", headers=admin_headers)
        assert verify_ok.status_code == 200
        assert verify_ok.json() == {"authenticated": True}

        seed_ok = client.post("/api/v1/demo/seed", headers=admin_headers)
        assert seed_ok.status_code == 201
        t_id = seed_ok.json()[0]["id"]

        # Unauthenticated mutations on nested resources return 401
        assert (
            client.post(
                f"/api/v1/tournaments/{t_id}/teams",
                json={"name": "Rogue", "tag": "ROG", "seed": 99},
            ).status_code
            == 401
        )
        assert client.post(f"/api/v1/tournaments/{t_id}/lobbies").status_code == 401

        # Public GET detail & standings remain open
        assert client.get(f"/api/v1/tournaments/{t_id}").status_code == 200
        assert client.get(f"/api/v1/tournaments/{t_id}/standings").status_code == 200


def test_redis_unavailable_graceful_in_memory_fallback(test_app, admin_headers, monkeypatch):
    async def broken_ping():
        raise RedisConnectionError("Simulated Redis outage")

    monkeypatch.setattr(test_app.state.redis_pubsub.redis, "ping", broken_ping)

    with TestClient(test_app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "database": "ok", "redis": "fallback"}

        t_resp = client.post(
            "/api/v1/tournaments",
            headers=admin_headers,
            json={"title": "Fallback Cup", "game_title": "bgmi"},
        )
        assert t_resp.status_code == 201
        t_id = t_resp.json()["id"]

        with client.websocket_connect(f"/ws/tournaments/{t_id}") as ws_t:
            lobby_resp = client.post(
                f"/api/v1/tournaments/{t_id}/lobbies",
                headers=admin_headers,
                json={"name": "Fallback Lobby"},
            )
            assert lobby_resp.status_code == 201
            msg = ws_t.receive_json()
            assert msg["event_type"] == "standings_update"
            assert msg["tournament_id"] == t_id


def test_public_hub_root_and_demo_seed_endpoint(test_app, admin_headers):
    with TestClient(test_app) as client:
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "text/html" in root_resp.headers["content-type"]
        assert "SideQuest SIG" in root_resp.text
        assert "https://www.instagram.com/sidequests.sst" in root_resp.text

        demo_resp = client.get("/demo")
        assert demo_resp.status_code == 200
        assert "text/html" in demo_resp.headers["content-type"]

        for asset_name in ("codm.png", "bgmi.png", "freefire.png", "fifa.png", "smashkarts.png"):
            asset_resp = client.get(f"/static/assets/{asset_name}")
            assert asset_resp.status_code == 200
            assert len(asset_resp.content) > 1000

        seed_resp = client.post("/api/v1/demo/seed", headers=admin_headers)
        assert seed_resp.status_code == 201
        seeded = seed_resp.json()
        assert len(seeded) == 5
        assert {t["game_title"] for t in seeded} == {
            "codm",
            "bgmi",
            "free_fire",
            "fifa",
            "smash_karts",
        }


@pytest.mark.asyncio
async def test_fifa_head_to_head_disables_veto_and_allows_direct_scoring(client):
    create_resp = await client.post(
        "/api/v1/tournaments",
        json={
            "title": "EA FC 26 1v1 Cup",
            "game_title": "fifa",
        },
    )
    assert create_resp.status_code == 201
    t_data = create_resp.json()
    assert t_data["format_type"] == "head_to_head"
    assert t_data["veto_enabled"] is False
    tournament_id = t_data["id"]

    players = []
    for seed in range(1, 5):
        r = await client.post(
            f"/api/v1/tournaments/{tournament_id}/teams",
            json={"name": f"FC Pro {seed}", "tag": f"FC{seed}", "seed": seed},
        )
        assert r.status_code == 201
        players.append(r.json())

    gen = await client.post(
        f"/api/v1/tournaments/{tournament_id}/generate-bracket",
        json={"best_of": 1},
    )
    assert gen.status_code == 201
    matches = gen.json()["matches"]
    sf1 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 1)
    finals = next(m for m in matches if m["round_number"] == 2)

    # Veto must be rejected when veto_enabled=False
    veto_resp = await client.post(
        f"/api/v1/matches/{sf1['id']}/veto",
        json={"team_id": sf1["team_a_id"], "action": "ban", "map_name": "Summit"},
    )
    assert veto_resp.status_code == 400

    # Direct score update and match completion work without vetoes
    evt_resp = await client.post(
        f"/api/v1/matches/{sf1['id']}/events",
        json={
            "game_number": 1,
            "event_type": "score_update",
            "payload": {"mode": "Full Time", "score_a": 3, "score_b": 2},
            "series_score_a": 3,
            "series_score_b": 2,
        },
    )
    assert evt_resp.status_code == 201

    comp_resp = await client.post(
        f"/api/v1/matches/{sf1['id']}/complete",
        json={"winner_id": sf1["team_a_id"], "score_a": 3, "score_b": 2},
    )
    assert comp_resp.status_code == 200
    assert comp_resp.json()["advanced_to_match_id"] == finals["id"]
    assert comp_resp.json()["advanced_slot"] == "team_a_id"


def test_bgmi_and_free_fire_battle_royale_scoring_and_ws_broadcast(test_app, admin_headers):
    with TestClient(test_app) as client:
        # BGMI tournament
        bgmi_resp = client.post(
            "/api/v1/tournaments",
            headers=admin_headers,
            json={"title": "BGMI Pro Scrims", "game_title": "bgmi"},
        )
        assert bgmi_resp.status_code == 201
        bgmi = bgmi_resp.json()
        assert bgmi["format_type"] == "battle_royale"
        assert bgmi["veto_enabled"] is False
        t_id = bgmi["id"]

        squads = []
        for seed in range(1, 5):
            r = client.post(
                f"/api/v1/tournaments/{t_id}/teams",
                headers=admin_headers,
                json={"name": f"Squad {seed}", "tag": f"SQ{seed}", "seed": seed},
            )
            assert r.status_code == 201
            squads.append(r.json())

        # Bracket generation rejected for battle_royale
        bad_bracket = client.post(
            f"/api/v1/tournaments/{t_id}/generate-bracket",
            headers=admin_headers,
        )
        assert bad_bracket.status_code == 400

        with client.websocket_connect(f"/ws/tournaments/{t_id}") as ws_tournament:
            l1_resp = client.post(
                f"/api/v1/tournaments/{t_id}/lobbies",
                headers=admin_headers,
                json={"name": "Match 1 — Erangel", "map_name": "Erangel"},
            )
            assert l1_resp.status_code == 201
            lobby1 = l1_resp.json()
            created_msg = ws_tournament.receive_json()
            assert created_msg["event_type"] == "standings_update"
            assert created_msg["tournament_id"] == t_id

            # Squad 1: #1 (10 pts) + 8 kills (8) = 18 pts, 1 WWCD
            # Squad 2: #2 (6 pts) + 5 kills (5) = 11 pts
            res1 = client.post(
                f"/api/v1/lobbies/{lobby1['id']}/results",
                headers=admin_headers,
                json={
                    "results": [
                        {"team_id": squads[0]["id"], "placement": 1, "kills": 8},
                        {"team_id": squads[1]["id"], "placement": 2, "kills": 5},
                        {"team_id": squads[2]["id"], "placement": 3, "kills": 3},
                        {"team_id": squads[3]["id"], "placement": 4, "kills": 1},
                    ]
                },
            )
            assert res1.status_code == 200
            standings_msg = ws_tournament.receive_json()
            assert standings_msg["event_type"] == "standings_update"
            assert standings_msg["lobby_id"] == lobby1["id"]
            assert standings_msg["data"]["standings"][0]["team_id"] == squads[0]["id"]
            assert standings_msg["data"]["standings"][0]["total_points"] == 18
            assert standings_msg["data"]["standings"][0]["wins"] == 1

            # Lobby 2: Squad 2 wins (#1 = 10 + 10 kills = 20, cumulative 31)
            # Squad 1 places #3 (5 + 2 kills = 7, cumulative 25)
            l2_resp = client.post(
                f"/api/v1/tournaments/{t_id}/lobbies",
                headers=admin_headers,
                json={},
            )
            assert l2_resp.status_code == 201
            lobby2 = l2_resp.json()
            ws_tournament.receive_json()  # lobby created event

            res2 = client.post(
                f"/api/v1/lobbies/{lobby2['id']}/results",
                headers=admin_headers,
                json={
                    "results": [
                        {"team_id": squads[1]["id"], "placement": 1, "kills": 10},
                        {"team_id": squads[2]["id"], "placement": 2, "kills": 4},
                        {"team_id": squads[0]["id"], "placement": 3, "kills": 2},
                        {"team_id": squads[3]["id"], "placement": 4, "kills": 0},
                    ]
                },
            )
            assert res2.status_code == 200
            standings = res2.json()["standings"]
            assert standings[0]["team_id"] == squads[1]["id"]
            assert standings[0]["total_points"] == 31
            assert standings[0]["matches_played"] == 2
            assert standings[1]["team_id"] == squads[0]["id"]
            assert standings[1]["total_points"] == 25


@pytest.mark.asyncio
async def test_smash_karts_solo_ffa_lobby_standings(client):
    sk_resp = await client.post(
        "/api/v1/tournaments",
        json={"title": "Smash Karts Deathmatch", "game_title": "smash_karts"},
    )
    assert sk_resp.status_code == 201
    sk = sk_resp.json()
    assert sk["format_type"] == "ffa_lobby"
    assert sk["veto_enabled"] is False
    t_id = sk["id"]

    players = []
    for seed in range(1, 11):
        r = await client.post(
            f"/api/v1/tournaments/{t_id}/teams",
            json={"name": f"Player {seed}", "tag": f"P{seed}", "seed": seed},
        )
        assert r.status_code == 201
        players.append(r.json())

    lobby_resp = await client.post(
        f"/api/v1/tournaments/{t_id}/lobbies",
        json={"name": "Heat 1 — Smash Island"},
    )
    assert lobby_resp.status_code == 201
    lobby_id = lobby_resp.json()["id"]

    # Reverse placements so Player 10 wins Heat 1 (#1 = 10 place pts + 9 kills = 19 pts)
    results_payload = [
        {
            "team_id": players[10 - rank]["id"],
            "placement": rank,
            "kills": 10 - rank,
        }
        for rank in range(1, 11)
    ]
    res = await client.post(
        f"/api/v1/lobbies/{lobby_id}/results",
        json={"results": results_payload},
    )
    assert res.status_code == 200
    standings = res.json()["standings"]
    assert len(standings) == 10
    assert standings[0]["team_id"] == players[9]["id"]
    assert standings[0]["placement_points"] == 10
    assert standings[0]["kills"] == 9
    assert standings[0]["total_points"] == 19
    assert standings[0]["wins"] == 1

    # Duplicate placement (two teams at placement=1) returns 400 Bad Request
    dup_place_payload = list(results_payload)
    dup_place_payload[1] = {**dup_place_payload[1], "placement": 1}
    dup_place_resp = await client.post(
        f"/api/v1/lobbies/{lobby_id}/results",
        json={"results": dup_place_payload},
    )
    assert dup_place_resp.status_code == 400
    assert (
        dup_place_resp.json()["detail"]
        == "Duplicate placement detected: each team must have a unique finishing position"
    )

    # Re-submitting / editing completed lobby replaces old rows without double-counting
    edited_payload = [
        {
            "team_id": players[rank - 1]["id"],
            "placement": rank,
            "kills": 5 if rank == 1 else 1,
        }
        for rank in range(1, 11)
    ]
    edit_resp = await client.post(
        f"/api/v1/lobbies/{lobby_id}/results",
        json={"results": edited_payload},
    )
    assert edit_resp.status_code == 200
    edited_standings = edit_resp.json()["standings"]
    # Player 1 is now #1 (10 place pts + 5 kills = 15 total, matches_played still 1!)
    assert edited_standings[0]["team_id"] == players[0]["id"]
    assert edited_standings[0]["matches_played"] == 1
    assert edited_standings[0]["total_points"] == 15
    # Player 10 dropped to #10 (0 place pts + 1 kill = 1 total, NOT 19 + 1)
    p10_row = next(s for s in edited_standings if s["team_id"] == players[9]["id"])
    assert p10_row["matches_played"] == 1
    assert p10_row["total_points"] == 1

    # Public GET /tournaments/{id}/lobbies returns full per-match breakdowns
    lobbies_resp = await client.get(
        f"/api/v1/tournaments/{t_id}/lobbies",
        headers={},
    )
    assert lobbies_resp.status_code == 200
    lobbies_data = lobbies_resp.json()
    assert len(lobbies_data) == 1
    assert lobbies_data[0]["lobby_number"] == 1
    assert len(lobbies_data[0]["results"]) == 10
    first_row = lobbies_data[0]["results"][0]
    assert first_row["team_id"] == players[0]["id"]
    assert first_row["team_name"] == "Player 1"
    assert first_row["team_tag"] == "P1"
    assert first_row["placement"] == 1
    assert first_row["kills"] == 5
    assert first_row["placement_points"] == 10
    assert first_row["kill_points"] == 5
    assert first_row["total_points"] == 15

    # Standings endpoint matches cumulative standings
    get_standings = await client.get(f"/api/v1/tournaments/{t_id}/standings")
    assert get_standings.status_code == 200
    assert get_standings.json()[0]["team_id"] == players[0]["id"]


def test_tournament_timeline_timestamps_and_schedule_update(test_app, admin_headers):
    with TestClient(test_app) as client:
        reg_close = "2026-12-10T10:00:00Z"
        kickoff = "2026-12-10T12:00:00Z"
        create_resp = client.post(
            "/api/v1/tournaments",
            headers=admin_headers,
            json={
                "title": "Timeline Championship",
                "game_title": "codm",
                "registration_closes_at": reg_close,
                "starts_at": kickoff,
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        t_id = created["id"]
        assert created["registration_closes_at"].startswith("2026-12-10T10:00:00")
        assert created["starts_at"].startswith("2026-12-10T12:00:00")

        # Unauthenticated PATCH /schedule returns 401
        unauth_patch = client.patch(
            f"/api/v1/tournaments/{t_id}/schedule",
            json={"status": "live"},
        )
        assert unauth_patch.status_code == 401

        with client.websocket_connect(f"/ws/tournaments/{t_id}") as ws_t:
            new_reg = "2026-12-11T09:30:00Z"
            new_start = "2026-12-11T11:30:00Z"
            patch_resp = client.patch(
                f"/api/v1/tournaments/{t_id}/schedule",
                headers=admin_headers,
                json={
                    "registration_closes_at": new_reg,
                    "starts_at": new_start,
                    "status": "live",
                },
            )
            assert patch_resp.status_code == 200
            updated = patch_resp.json()
            assert updated["registration_closes_at"].startswith("2026-12-11T09:30:00")
            assert updated["starts_at"].startswith("2026-12-11T11:30:00")
            assert updated["status"] == "live"

            ws_msg = ws_t.receive_json()
            assert ws_msg["event_type"] == "schedule_update"
            assert ws_msg["data"]["status"] == "live"


def test_delete_tournament_requires_admin_key_and_cascades(test_app, admin_headers):
    with TestClient(test_app) as client:
        seed_resp = client.post("/api/v1/demo/seed", headers=admin_headers)
        assert seed_resp.status_code == 201
        seeded = seed_resp.json()
        # Pick both an H2H tournament (CODM with bracket matches) and a lobby tournament (BGMI)
        codm = next(t for t in seeded if t["game_title"] == "codm")
        bgmi = next(t for t in seeded if t["game_title"] == "bgmi")

        # Missing or wrong X-Admin-Key -> 401 Unauthorized
        assert client.delete(f"/api/v1/tournaments/{codm['id']}").status_code == 401
        assert (
            client.delete(
                f"/api/v1/tournaments/{codm['id']}",
                headers={"X-Admin-Key": "wrong-key"},
            ).status_code
            == 401
        )

        # Authenticated DELETE cascades cleanly -> 204, followed by 404 on GET
        with client.websocket_connect(f"/ws/tournaments/{codm['id']}") as ws_codm:
            del_codm = client.delete(
                f"/api/v1/tournaments/{codm['id']}",
                headers=admin_headers,
            )
            assert del_codm.status_code == 204
            ws_msg = ws_codm.receive_json()
            assert ws_msg["event_type"] == "tournament_deleted"

        assert client.get(f"/api/v1/tournaments/{codm['id']}").status_code == 404

        del_bgmi = client.delete(
            f"/api/v1/tournaments/{bgmi['id']}",
            headers=admin_headers,
        )
        assert del_bgmi.status_code == 204
        assert client.get(f"/api/v1/tournaments/{bgmi['id']}").status_code == 404

        # Deleting again returns 404
        assert (
            client.delete(
                f"/api/v1/tournaments/{bgmi['id']}",
                headers=admin_headers,
            ).status_code
            == 404
        )
