from starlette.testclient import TestClient

from app.services import discord_notifier

CODM_MAPS = [
    "Summit",
    "Hacienda",
    "Apocalypse",
    "Firing Range",
    "Coastal",
    "Raid",
    "Standoff",
]


def _bootstrap_match(sync_client: TestClient, admin_headers: dict[str, str]) -> tuple[str, dict]:
    t_resp = sync_client.post(
        "/api/v1/tournaments",
        headers=admin_headers,
        json={
            "title": "Live Telemetry Cup",
            "game": "codm",
            "format": "single_elim",
            "map_pool": CODM_MAPS,
        },
    )
    assert t_resp.status_code == 201
    tournament_id = t_resp.json()["id"]

    for seed in range(1, 5):
        r = sync_client.post(
            f"/api/v1/tournaments/{tournament_id}/teams",
            headers=admin_headers,
            json={"name": f"Roster {seed}", "tag": f"R{seed}", "seed": seed},
        )
        assert r.status_code == 201

    gen = sync_client.post(
        f"/api/v1/tournaments/{tournament_id}/generate-bracket",
        headers=admin_headers,
        json={"best_of": 3},
    )
    assert gen.status_code == 201
    matches = gen.json()["matches"]
    r1_m1 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 1)
    r1_m2 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 2)
    return tournament_id, {"m1": r1_m1, "m2": r1_m2}


def test_demo_playground_and_list_tournaments(test_app, admin_headers):
    with TestClient(test_app) as client:
        cors_resp = client.get(
            "/health",
            headers={"Origin": "http://localhost:3000"},
        )
        assert cors_resp.status_code == 200
        assert cors_resp.headers.get("access-control-allow-origin") == "http://localhost:3000"
        assert cors_resp.headers.get("access-control-allow-credentials") == "true"

        demo_resp = client.get("/demo")
        assert demo_resp.status_code == 200
        assert "text/html" in demo_resp.headers["content-type"]
        assert "SideQuest SIG" in demo_resp.text

        tournament_id, _ = _bootstrap_match(client, admin_headers)
        list_resp = client.get("/api/v1/tournaments")
        assert list_resp.status_code == 200
        tournaments = list_resp.json()
        assert any(t["id"] == tournament_id for t in tournaments)


def test_health_and_websocket_telemetry_broadcast(test_app, admin_headers, monkeypatch):
    # Verify Discord failure never fails API requests (FR-5.2)
    async def failing_discord_post(*args, **kwargs):
        raise RuntimeError("Simulated Discord outage")

    monkeypatch.setattr(discord_notifier, "_post_discord_embed", failing_discord_post)

    with TestClient(test_app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "database": "ok", "redis": "ok"}

        _, matches = _bootstrap_match(client, admin_headers)
        m1 = matches["m1"]
        m2 = matches["m2"]
        m1_id = m1["id"]
        m2_id = m2["id"]
        team_a = m1["team_a_id"]

        with (
            client.websocket_connect(f"/ws/matches/{m1_id}") as ws_m1_a,
            client.websocket_connect(f"/ws/matches/{m1_id}") as ws_m1_b,
            client.websocket_connect(f"/ws/matches/{m2_id}") as ws_m2,
        ):
            # 1. Veto action triggers veto_update telemetry on m1 subscribers only
            veto_resp = client.post(
                f"/api/v1/matches/{m1_id}/veto",
                headers=admin_headers,
                json={"team_id": team_a, "action": "ban", "map_name": "Summit"},
            )
            assert veto_resp.status_code == 201

            msg_a = ws_m1_a.receive_json()
            msg_b = ws_m1_b.receive_json()
            assert msg_a["event_type"] == "veto_update"
            assert msg_a["match_id"] == m1_id
            assert msg_a["data"]["step_order"] == 1
            assert msg_a["data"]["action"] == "ban"
            assert msg_a["data"]["map_name"] == "Summit"
            assert msg_b["data"] == msg_a["data"]

            # 2. Live score event triggers score_update telemetry
            event_resp = client.post(
                f"/api/v1/matches/{m1_id}/events",
                headers=admin_headers,
                json={
                    "game_number": 1,
                    "event_type": "score_update",
                    "payload": {"mode": "Hardpoint", "score_a": 185, "score_b": 142},
                    "series_score_a": 1,
                    "series_score_b": 0,
                },
            )
            assert event_resp.status_code == 201

            score_msg_a = ws_m1_a.receive_json()
            score_msg_b = ws_m1_b.receive_json()
            assert score_msg_a["event_type"] == "score_update"
            assert score_msg_a["match_id"] == m1_id
            assert score_msg_a["data"]["game_number"] == 1
            assert score_msg_a["data"]["payload"]["score_a"] == 185
            assert score_msg_a["data"]["score_a"] == 1
            assert score_msg_b["data"] == score_msg_a["data"]

            # 3. Disconnect one subscriber, verify remaining subscriber still receives match_completed
            ws_m1_b.close()

            complete_resp = client.post(
                f"/api/v1/matches/{m1_id}/complete",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 0},
            )
            assert complete_resp.status_code == 200

            completed_msg = ws_m1_a.receive_json()
            assert completed_msg["event_type"] == "match_completed"
            assert completed_msg["match_id"] == m1_id
            assert completed_msg["data"]["winner_id"] == team_a
            assert completed_msg["data"]["score_a"] == 2
            assert completed_msg["data"]["score_b"] == 0

            # Room isolation: send an event to m2 and confirm ws_m2 only gets m2's event
            m2_event = client.post(
                f"/api/v1/matches/{m2_id}/events",
                headers=admin_headers,
                json={
                    "game_number": 1,
                    "event_type": "score_update",
                    "payload": {"mode": "Search & Destroy", "score_a": 5, "score_b": 3},
                },
            )
            assert m2_event.status_code == 201
            m2_msg = ws_m2.receive_json()
            assert m2_msg["match_id"] == m2_id
            assert m2_msg["event_type"] == "score_update"
