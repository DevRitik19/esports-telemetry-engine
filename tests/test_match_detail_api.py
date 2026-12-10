from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import select
from starlette.testclient import TestClient

from app.models.match import MatchEvent


def _create_seeded_h2h_match(
    client: TestClient,
    admin_headers: dict[str, str],
    *,
    game_title: str = "codm",
    title: str = "Phase 2A Test Cup",
    best_of: int = 3,
    starts_at: str | None = "2026-12-10T15:00:00Z",
) -> tuple[str, dict, dict]:
    payload: dict = {
        "title": title,
        "game_title": game_title,
    }
    if starts_at is not None:
        payload["starts_at"] = starts_at

    t_resp = client.post("/api/v1/tournaments", headers=admin_headers, json=payload)
    assert t_resp.status_code == 201
    t_id = t_resp.json()["id"]

    for seed in range(1, 5):
        team_resp = client.post(
            f"/api/v1/tournaments/{t_id}/teams",
            headers=admin_headers,
            json={"name": f"Squad {seed}", "tag": f"SQ{seed}", "seed": seed},
        )
        assert team_resp.status_code == 201

    gen_resp = client.post(
        f"/api/v1/tournaments/{t_id}/generate-bracket",
        headers=admin_headers,
        json={"best_of": best_of},
    )
    assert gen_resp.status_code == 201
    matches = gen_resp.json()["matches"]
    sf1 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 1)
    finals = next(m for m in matches if m["round_number"] == 2 and m["match_number"] == 1)
    return t_id, sf1, finals


async def test_match_detail_codm_vetoes_chronological_events_and_completion(
    test_app,
    admin_headers,
    db_session_factory,
):
    with TestClient(test_app) as client:
        t_id, sf1, finals = _create_seeded_h2h_match(
            client,
            admin_headers,
            game_title="codm",
            title="CODM Winter Major",
            best_of=3,
        )
        match_id = sf1["id"]
        team_a = sf1["team_a_id"]
        team_b = sf1["team_b_id"]

        # Complete full BO3 veto sequence (6 steps -> auto-decider step 7)
        veto_actions = [
            (team_a, "ban", "Summit"),
            (team_b, "ban", "Hacienda"),
            (team_a, "pick", "Apocalypse"),
            (team_b, "pick", "Firing Range"),
            (team_a, "ban", "Coastal"),
            (team_b, "ban", "Raid"),
        ]
        for actor, action, map_name in veto_actions:
            vr = client.post(
                f"/api/v1/matches/{match_id}/veto",
                headers=admin_headers,
                json={"team_id": actor, "action": action, "map_name": map_name},
            )
            assert vr.status_code == 201

        # Record multiple live events with distinct payloads
        ev1 = client.post(
            f"/api/v1/matches/{match_id}/events",
            headers=admin_headers,
            json={
                "game_number": 1,
                "event_type": "score_update",
                "payload": {"mode": "Hardpoint", "map": "Apocalypse", "score_a": 250, "score_b": 188},
                "series_score_a": 1,
                "series_score_b": 0,
            },
        )
        assert ev1.status_code == 201
        ev2 = client.post(
            f"/api/v1/matches/{match_id}/events",
            headers=admin_headers,
            json={
                "game_number": 2,
                "event_type": "score_update",
                "payload": {"mode": "Search & Destroy", "map": "Firing Range", "score_a": 6, "score_b": 4},
                "series_score_a": 2,
                "series_score_b": 0,
            },
        )
        assert ev2.status_code == 201
        ev3 = client.post(
            f"/api/v1/matches/{match_id}/events",
            headers=admin_headers,
            json={
                "game_number": 2,
                "event_type": "map_summary",
                "payload": {"mvp": "ApexCaptain", "rounds_played": 10},
                "series_score_a": 2,
                "series_score_b": 0,
            },
        )
        assert ev3.status_code == 201

        # Adjust created_at explicitly to test strict chronological sorting even if created out-of-order
        ev1_id = ev1.json()["id"]
        ev2_id = ev2.json()["id"]
        ev3_id = ev3.json()["id"]

    base_ts = datetime(2026, 12, 10, 15, 5, 0, tzinfo=UTC)
    async with db_session_factory() as session:
        rows = list((await session.execute(select(MatchEvent))).scalars().all())
        by_id = {str(r.id): r for r in rows}
        by_id[ev1_id].created_at = base_ts
        by_id[ev2_id].created_at = base_ts + timedelta(minutes=8)
        by_id[ev3_id].created_at = base_ts + timedelta(minutes=9)
        await session.commit()

    with TestClient(test_app) as client:
        # Complete match
        comp = client.post(
            f"/api/v1/matches/{match_id}/complete",
            headers=admin_headers,
            json={"winner_id": team_a, "score_a": 2, "score_b": 0},
        )
        assert comp.status_code == 200

        # Public GET without X-Admin-Key succeeds
        detail_resp = client.get(f"/api/v1/matches/{match_id}")
        assert detail_resp.status_code == 200
        body = detail_resp.json()

        # Metadata & team summaries
        assert body["id"] == match_id
        assert body["tournament_id"] == t_id
        assert body["tournament_title"] == "CODM Winter Major"
        assert body["game_title"] == "codm"
        assert body["format_type"] == "head_to_head"
        assert body["veto_enabled"] is True
        assert body["round_number"] == 1
        assert body["match_number"] == 1
        assert body["best_of"] == 3
        assert body["status"] == "completed"
        assert body["scheduled_at"].startswith("2026-12-10T15:00:00")
        assert body["winner_id"] == team_a
        assert body["score_a"] == 2
        assert body["score_b"] == 0
        assert body["completed_at"] is not None

        assert body["team_a"] == {"id": team_a, "name": "Squad 1", "tag": "SQ1", "seed": 1}
        assert body["team_b"] == {"id": team_b, "name": "Squad 4", "tag": "SQ4", "seed": 4}

        # Veto history ordered 1..7 including auto-decider Standoff
        assert len(body["vetoes"]) == 7
        assert [v["step_order"] for v in body["vetoes"]] == [1, 2, 3, 4, 5, 6, 7]
        assert body["vetoes"][-1]["action"] == "decider"
        assert body["vetoes"][-1]["map_name"] == "Standoff"
        assert body["vetoes"][-1]["team_id"] is None

        # Persisted MatchEvent history in chronological order with exact payloads preserved
        assert [e["id"] for e in body["events"]] == [ev1_id, ev2_id, ev3_id]
        assert [e["game_number"] for e in body["events"]] == [1, 2, 2]
        assert [e["event_type"] for e in body["events"]] == [
            "score_update",
            "score_update",
            "map_summary",
        ]
        assert body["events"][0]["payload"] == {
            "mode": "Hardpoint",
            "map": "Apocalypse",
            "score_a": 250,
            "score_b": 188,
        }
        assert body["events"][2]["payload"] == {"mvp": "ApexCaptain", "rounds_played": 10}
        assert all("created_at" in e and e["created_at"] for e in body["events"])

        # TBD finals match still works cleanly with team_b=None and empty events
        finals_resp = client.get(f"/api/v1/matches/{finals['id']}")
        assert finals_resp.status_code == 200
        finals_body = finals_resp.json()
        assert finals_body["team_a"]["id"] == team_a
        assert finals_body["team_b"] is None
        assert finals_body["events"] == []
        assert finals_body["vetoes"] == []


def test_match_detail_fifa_public_access_and_backward_compatibility(test_app, admin_headers):
    with TestClient(test_app) as client:
        t_id, sf1, _ = _create_seeded_h2h_match(
            client,
            admin_headers,
            game_title="fifa",
            title="EA FC Campus Cup",
            best_of=1,
            starts_at=None,
        )
        match_id = sf1["id"]

        ev_resp = client.post(
            f"/api/v1/matches/{match_id}/events",
            headers=admin_headers,
            json={
                "game_number": 1,
                "event_type": "score_update",
                "payload": {"mode": "Halftime", "score_a": 2, "score_b": 1},
                "series_score_a": 2,
                "series_score_b": 1,
            },
        )
        assert ev_resp.status_code == 201

        # Public read access without X-Admin-Key
        match_resp = client.get(f"/api/v1/matches/{match_id}")
        assert match_resp.status_code == 200
        m_body = match_resp.json()
        assert m_body["game_title"] == "fifa"
        assert m_body["veto_enabled"] is False
        assert m_body["vetoes"] == []
        assert len(m_body["events"]) == 1
        assert m_body["events"][0]["payload"] == {"mode": "Halftime", "score_a": 2, "score_b": 1}
        assert m_body["status"] == "in_progress"

        # Existing tournament detail endpoint remains backward compatible (no events field injected on MatchRead)
        t_detail_resp = client.get(f"/api/v1/tournaments/{t_id}")
        assert t_detail_resp.status_code == 200
        t_detail = t_detail_resp.json()
        sf1_in_tournament = next(m for m in t_detail["matches"] if m["id"] == match_id)
        assert "vetoes" in sf1_in_tournament
        assert "events" not in sf1_in_tournament
        assert sf1_in_tournament["score_a"] == 2
        assert sf1_in_tournament["score_b"] == 1


def test_match_detail_404_and_write_routes_stay_admin_protected(test_app, admin_headers):
    with TestClient(test_app) as client:
        # Unknown UUID -> 404 Not Found (public)
        unknown_id = uuid4()
        assert client.get(f"/api/v1/matches/{unknown_id}").status_code == 404
        # Invalid UUID format -> 422 Unprocessable Entity
        assert client.get("/api/v1/matches/not-a-valid-uuid").status_code == 422

        _, sf1, _ = _create_seeded_h2h_match(client, admin_headers, game_title="codm")
        match_id = sf1["id"]
        team_a = sf1["team_a_id"]

        # Public GET works
        assert client.get(f"/api/v1/matches/{match_id}").status_code == 200

        # Existing write routes still reject missing or invalid X-Admin-Key with 401
        assert (
            client.post(
                f"/api/v1/matches/{match_id}/veto",
                json={"team_id": team_a, "action": "ban", "map_name": "Summit"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/v1/matches/{match_id}/events",
                json={"game_number": 1, "event_type": "score_update", "payload": {"score_a": 1, "score_b": 0}},
            ).status_code
            == 401
        )
        assert (
            client.post(
                f"/api/v1/matches/{match_id}/complete",
                headers={"X-Admin-Key": "wrong-key"},
                json={"winner_id": team_a, "score_a": 2, "score_b": 0},
            ).status_code
            == 401
        )


async def test_match_detail_event_ordering_tiebreaker_is_deterministic(
    test_app,
    admin_headers,
    db_session_factory,
):
    with TestClient(test_app) as client:
        _, sf1, _ = _create_seeded_h2h_match(client, admin_headers, game_title="codm")
        match_id = sf1["id"]

        ev_ids = []
        for idx in range(3):
            r = client.post(
                f"/api/v1/matches/{match_id}/events",
                headers=admin_headers,
                json={
                    "game_number": 1,
                    "event_type": "score_update",
                    "payload": {"tick": idx},
                },
            )
            assert r.status_code == 201
            ev_ids.append(r.json()["id"])

    identical_ts = datetime(2026, 12, 10, 16, 0, 0, tzinfo=UTC)
    async with db_session_factory() as session:
        rows = list((await session.execute(select(MatchEvent))).scalars().all())
        for row in rows:
            row.created_at = identical_ts
        await session.commit()

    with TestClient(test_app) as client:
        first_read = client.get(f"/api/v1/matches/{match_id}").json()["events"]
        second_read = client.get(f"/api/v1/matches/{match_id}").json()["events"]
        expected_ids = sorted(ev_ids)
        assert [e["id"] for e in first_read] == expected_ids
        assert [e["id"] for e in second_read] == expected_ids
