from uuid import UUID

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.models.match import Match, MatchEvent
from app.services.bracket_engine import correct_match_result, transition_match_status


def _setup_h2h_bracket(
    client: TestClient,
    admin_headers: dict[str, str],
    *,
    game_title: str = "codm",
    best_of: int = 3,
) -> tuple[str, dict, dict, dict]:
    t_resp = client.post(
        "/api/v1/tournaments",
        headers=admin_headers,
        json={"title": f"Phase 2B {game_title.upper()} Cup", "game_title": game_title},
    )
    assert t_resp.status_code == 201
    t_id = t_resp.json()["id"]

    for seed in range(1, 5):
        r = client.post(
            f"/api/v1/tournaments/{t_id}/teams",
            headers=admin_headers,
            json={"name": f"Roster {seed}", "tag": f"R{seed}", "seed": seed},
        )
        assert r.status_code == 201

    gen = client.post(
        f"/api/v1/tournaments/{t_id}/generate-bracket",
        headers=admin_headers,
        json={"best_of": best_of},
    )
    assert gen.status_code == 201
    matches = gen.json()["matches"]
    sf1 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 1)
    sf2 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 2)
    finals = next(m for m in matches if m["round_number"] == 2 and m["match_number"] == 1)
    return t_id, sf1, sf2, finals


def test_match_lifecycle_transitions_guards_and_audit_events(test_app, admin_headers):
    with TestClient(test_app) as client:
        _, sf1, sf2, finals = _setup_h2h_bracket(client, admin_headers, game_title="codm", best_of=3)
        m1_id = sf1["id"]
        m2_id = sf2["id"]
        team_a = sf1["team_a_id"]

        # Invalid transition: pending -> paused (409) and pending -> completed via /status (409)
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/status",
                headers=admin_headers,
                json={"status": "paused"},
            ).status_code
            == 409
        )
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/status",
                headers=admin_headers,
                json={"status": "completed"},
            ).status_code
            == 409
        )

        # 1. pending -> live
        go_live = client.patch(
            f"/api/v1/matches/{m1_id}/status",
            headers=admin_headers,
            json={"status": "live", "reason": "Captains ready", "actor_label": "Ref One"},
        )
        assert go_live.status_code == 200
        live_body = go_live.json()
        assert live_body["previous_status"] == "pending"
        assert live_body["match"]["status"] == "live"
        assert live_body["event"]["event_type"] == "status_change"
        assert live_body["event"]["payload"]["previous_status"] == "pending"
        assert live_body["event"]["payload"]["new_status"] == "live"
        assert live_body["event"]["payload"]["reason"] == "Captains ready"
        assert live_body["event"]["payload"]["actor_label"] == "Ref One"
        assert "changed_at" in live_body["event"]["payload"]

        # Reject live -> completed via /status (must use /complete)
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/status",
                headers=admin_headers,
                json={"status": "completed"},
            ).status_code
            == 409
        )

        # 2. live -> paused
        pause_resp = client.patch(
            f"/api/v1/matches/{m1_id}/status",
            headers=admin_headers,
            json={"status": "paused", "reason": "Disconnect", "actor_label": "Ref One"},
        )
        assert pause_resp.status_code == 200
        assert pause_resp.json()["match"]["status"] == "paused"

        # 6. Paused match rejects score, veto, and completion writes (409)
        assert (
            client.post(
                f"/api/v1/matches/{m1_id}/events",
                headers=admin_headers,
                json={"game_number": 1, "event_type": "score_update", "payload": {"score_a": 1, "score_b": 0}},
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"/api/v1/matches/{m1_id}/veto",
                headers=admin_headers,
                json={"team_id": team_a, "action": "ban", "map_name": "Summit"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                f"/api/v1/matches/{m1_id}/complete",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 0},
            ).status_code
            == 409
        )

        # 3. paused -> live
        resume_resp = client.patch(
            f"/api/v1/matches/{m1_id}/status",
            headers=admin_headers,
            json={"status": "live", "reason": "All reconnected"},
        )
        assert resume_resp.status_code == 200
        assert resume_resp.json()["match"]["status"] == "live"

        # Resumed live match accepts veto, score events, and /complete advancing bracket
        assert (
            client.post(
                f"/api/v1/matches/{m1_id}/veto",
                headers=admin_headers,
                json={"team_id": team_a, "action": "ban", "map_name": "Summit"},
            ).status_code
            == 201
        )
        assert (
            client.post(
                f"/api/v1/matches/{m1_id}/events",
                headers=admin_headers,
                json={"game_number": 1, "event_type": "score_update", "payload": {"score_a": 250, "score_b": 100}},
            ).status_code
            == 201
        )
        comp = client.post(
            f"/api/v1/matches/{m1_id}/complete",
            headers=admin_headers,
            json={"winner_id": team_a, "score_a": 2, "score_b": 0},
        )
        assert comp.status_code == 200
        assert comp.json()["advanced_to_match_id"] == finals["id"]
        assert comp.json()["advanced_slot"] == "team_a_id"

        # Completed match rejects lifecycle changes via /status (409)
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/status",
                headers=admin_headers,
                json={"status": "live"},
            ).status_code
            == 409
        )

        # 4. Cancellation from eligible non-terminal state (and in_progress -> paused compatibility)
        assert (
            client.post(
                f"/api/v1/matches/{m2_id}/events",
                headers=admin_headers,
                json={"game_number": 1, "event_type": "score_update", "payload": {"score_a": 50, "score_b": 40}},
            ).status_code
            == 201
        )
        assert (
            client.patch(
                f"/api/v1/matches/{m2_id}/status",
                headers=admin_headers,
                json={"status": "paused", "reason": "Check"},
            ).status_code
            == 200
        )
        cancel_resp = client.patch(
            f"/api/v1/matches/{m2_id}/status",
            headers=admin_headers,
            json={"status": "cancelled", "reason": "Forfeit"},
        )
        assert cancel_resp.status_code == 200
        assert cancel_resp.json()["match"]["status"] == "cancelled"

        # Cancelled match rejects writes and further lifecycle changes (409)
        assert (
            client.post(
                f"/api/v1/matches/{m2_id}/events",
                headers=admin_headers,
                json={"game_number": 1, "event_type": "score_update", "payload": {"score_a": 1, "score_b": 0}},
            ).status_code
            == 409
        )
        assert (
            client.patch(
                f"/api/v1/matches/{m2_id}/status",
                headers=admin_headers,
                json={"status": "live"},
            ).status_code
            == 409
        )


def test_result_correction_score_only_validation_and_get_history(test_app, admin_headers):
    with TestClient(test_app) as client:
        _, sf1, sf2, _ = _setup_h2h_bracket(client, admin_headers, game_title="codm", best_of=3)
        m1_id = sf1["id"]
        team_a = sf1["team_a_id"]
        outsider_id = sf2["team_a_id"]

        # Incomplete match cannot be corrected (409)
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 0, "reason": "Premature edit"},
            ).status_code
            == 409
        )

        # Complete match as 2-0 for team_a
        assert (
            client.post(
                f"/api/v1/matches/{m1_id}/complete",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 0},
            ).status_code
            == 200
        )

        # Invalid winner (outsider) -> 400
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers=admin_headers,
                json={"winner_id": outsider_id, "score_a": 2, "score_b": 0, "reason": "Wrong team"},
            ).status_code
            == 400
        )

        # Contradictory / impossible scores -> 400 / 422
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 1, "score_b": 2, "reason": "Flipped scores"},
            ).status_code
            == 400
        )
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 3, "score_b": 0, "reason": "Impossible BO3 score"},
            ).status_code
            == 400
        )
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 1, "reason": "   "},
            ).status_code
            == 422
        )

        # Valid score-only correction: 2-0 -> 2-1
        corr = client.patch(
            f"/api/v1/matches/{m1_id}/result",
            headers=admin_headers,
            json={
                "winner_id": team_a,
                "score_a": 2,
                "score_b": 1,
                "reason": "Fixed Map 2 round tally",
                "actor_label": "Lead Admin",
            },
        )
        assert corr.status_code == 200
        c_body = corr.json()
        assert c_body["next_match_updated"] is False
        assert c_body["match"]["score_a"] == 2
        assert c_body["match"]["score_b"] == 1
        assert c_body["match"]["winner_id"] == team_a

        ev = c_body["event"]
        assert ev["event_type"] == "result_correction"
        assert ev["payload"]["before"] == {
            "winner_id": team_a,
            "score_a": 2,
            "score_b": 0,
            "status": "completed",
        }
        assert ev["payload"]["after"] == {
            "winner_id": team_a,
            "score_a": 2,
            "score_b": 1,
            "status": "completed",
        }
        assert ev["payload"]["reason"] == "Fixed Map 2 round tally"
        assert ev["payload"]["actor_label"] == "Lead Admin"
        assert "corrected_at" in ev["payload"]

        # Verify Phase 2A GET /matches/{id} exposes the correction event publicly
        get_resp = client.get(f"/api/v1/matches/{m1_id}")
        assert get_resp.status_code == 200
        events = get_resp.json()["events"]
        assert [e["event_type"] for e in events] == ["result_correction"]

        # Also verify FIFA BO1 goal-scoreline correction (3-1 -> 4-2)
        _, fifa_sf1, _, _ = _setup_h2h_bracket(client, admin_headers, game_title="fifa", best_of=1)
        assert (
            client.post(
                f"/api/v1/matches/{fifa_sf1['id']}/complete",
                headers=admin_headers,
                json={"winner_id": fifa_sf1["team_a_id"], "score_a": 3, "score_b": 1},
            ).status_code
            == 200
        )
        fifa_corr = client.patch(
            f"/api/v1/matches/{fifa_sf1['id']}/result",
            headers=admin_headers,
            json={
                "winner_id": fifa_sf1["team_b_id"],
                "score_a": 2,
                "score_b": 4,
                "reason": "Corrected penalty shootout tally",
            },
        )
        assert fifa_corr.status_code == 200
        assert fifa_corr.json()["next_match_updated"] is True
        assert fifa_corr.json()["match"]["winner_id"] == fifa_sf1["team_b_id"]
        assert fifa_corr.json()["match"]["score_b"] == 4


async def test_result_correction_downstream_bracket_guards_and_auth(
    test_app,
    admin_headers,
    db_session_factory,
):
    with TestClient(test_app) as client:
        _, sf1, sf2, finals = _setup_h2h_bracket(client, admin_headers, game_title="codm", best_of=3)
        m1_id = sf1["id"]
        m2_id = sf2["id"]
        finals_id = finals["id"]
        team_a = sf1["team_a_id"]
        team_b = sf1["team_b_id"]
        sf2_winner = sf2["team_a_id"]

        # Complete SF1 (team_a advances to Finals.team_a_id) and SF2 (sf2_winner advances to Finals.team_b_id)
        assert (
            client.post(
                f"/api/v1/matches/{m1_id}/complete",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 0},
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/matches/{m2_id}/complete",
                headers=admin_headers,
                json={"winner_id": sf2_winner, "score_a": 2, "score_b": 0},
            ).status_code
            == 200
        )

        # Auth checks on new Phase 2B endpoints
        assert (
            client.patch(
                f"/api/v1/matches/{finals_id}/status",
                json={"status": "live"},
            ).status_code
            == 401
        )
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers={"X-Admin-Key": "wrong-key"},
                json={"winner_id": team_b, "score_a": 1, "score_b": 2, "reason": "No auth"},
            ).status_code
            == 401
        )

        # 11. Downstream Finals is pending -> winner flip updates Finals.team_a_id cleanly
        flip_ok = client.patch(
            f"/api/v1/matches/{m1_id}/result",
            headers=admin_headers,
            json={"winner_id": team_b, "score_a": 1, "score_b": 2, "reason": "Disqualification flip"},
        )
        assert flip_ok.status_code == 200
        assert flip_ok.json()["next_match_updated"] is True
        finals_after_flip = client.get(f"/api/v1/matches/{finals_id}").json()
        assert finals_after_flip["team_a"]["id"] == team_b

        # 12. Start Finals (pending -> live): downstream is now live, so winner change is rejected (409)
        assert (
            client.patch(
                f"/api/v1/matches/{finals_id}/status",
                headers=admin_headers,
                json={"status": "live"},
            ).status_code
            == 200
        )
        blocked_when_live = client.patch(
            f"/api/v1/matches/{m1_id}/result",
            headers=admin_headers,
            json={"winner_id": team_a, "score_a": 2, "score_b": 1, "reason": "Too late to flip"},
        )
        assert blocked_when_live.status_code == 409
        # Score-only correction still works safely
        assert (
            client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers=admin_headers,
                json={"winner_id": team_b, "score_a": 0, "score_b": 2, "reason": "Score typo only"},
            ).status_code
            == 200
        )

        # Complete Finals: completed downstream match also rejects winner change (409)
        assert (
            client.post(
                f"/api/v1/matches/{finals_id}/complete",
                headers=admin_headers,
                json={"winner_id": team_b, "score_a": 2, "score_b": 0},
            ).status_code
            == 200
        )
        blocked_when_done = client.patch(
            f"/api/v1/matches/{m1_id}/result",
            headers=admin_headers,
            json={"winner_id": team_a, "score_a": 2, "score_b": 1, "reason": "After finals done"},
        )
        assert blocked_when_done.status_code == 409

    # 13. Previous winner no longer occupies downstream slot -> 409 Conflict
    with TestClient(test_app) as client:
        _, sf1_b, _, finals_b = _setup_h2h_bracket(client, admin_headers, game_title="codm", best_of=3)
        b_m1_id = sf1_b["id"]
        b_finals_id = finals_b["id"]
        b_team_a = sf1_b["team_a_id"]
        b_team_b = sf1_b["team_b_id"]

        assert (
            client.post(
                f"/api/v1/matches/{b_m1_id}/complete",
                headers=admin_headers,
                json={"winner_id": b_team_a, "score_a": 2, "score_b": 0},
            ).status_code
            == 200
        )

    async with db_session_factory() as session:
        row = (
            await session.execute(select(Match).where(Match.id == UUID(b_finals_id)))
        ).scalar_one()
        row.team_a_id = None
        await session.commit()

    with TestClient(test_app) as client:
        slot_mismatch = client.patch(
            f"/api/v1/matches/{b_m1_id}/result",
            headers=admin_headers,
            json={"winner_id": b_team_b, "score_a": 1, "score_b": 2, "reason": "Slot tampered"},
        )
        assert slot_mismatch.status_code == 409


async def test_slot_consistency_non_parity_feeders_opposite_slot_untouched_and_rollback(
    test_app,
    admin_headers,
    db_session_factory,
):
    # Re-number both feeders to even match_numbers (2 and 4) where naive parity fails.
    with TestClient(test_app) as client:
        _, sf1, sf2, finals = _setup_h2h_bracket(client, admin_headers, game_title="codm", best_of=3)
        sf1_id = sf1["id"]
        sf2_id = sf2["id"]
        finals_id = finals["id"]
        sf1_a, sf1_b = sf1["team_a_id"], sf1["team_b_id"]
        sf2_a, sf2_b = sf2["team_a_id"], sf2["team_b_id"]

    async with db_session_factory() as session:
        m1 = (await session.execute(select(Match).where(Match.id == UUID(sf1_id)))).scalar_one()
        m2 = (await session.execute(select(Match).where(Match.id == UUID(sf2_id)))).scalar_one()
        m2.match_number = 4
        await session.flush()
        m1.match_number = 2
        await session.commit()

    with TestClient(test_app) as client:
        comp1 = client.post(
            f"/api/v1/matches/{sf1_id}/complete",
            headers=admin_headers,
            json={"winner_id": sf1_a, "score_a": 2, "score_b": 0},
        )
        assert comp1.status_code == 200
        assert comp1.json()["advanced_slot"] == "team_a_id"

        comp2 = client.post(
            f"/api/v1/matches/{sf2_id}/complete",
            headers=admin_headers,
            json={"winner_id": sf2_a, "score_a": 2, "score_b": 1},
        )
        assert comp2.status_code == 200
        assert comp2.json()["advanced_slot"] == "team_b_id"

        finals_mid = client.get(f"/api/v1/matches/{finals_id}").json()
        assert finals_mid["team_a"]["id"] == sf1_a
        assert finals_mid["team_b"]["id"] == sf2_a

        # Correct feeder #1 -> updates team_a_id ONLY, leaves team_b_id intact
        corr1 = client.patch(
            f"/api/v1/matches/{sf1_id}/result",
            headers=admin_headers,
            json={"winner_id": sf1_b, "score_a": 1, "score_b": 2, "reason": "Feeder 1 overturned"},
        )
        assert corr1.status_code == 200
        assert corr1.json()["next_match_updated"] is True
        finals_after_1 = client.get(f"/api/v1/matches/{finals_id}").json()
        assert finals_after_1["team_a"]["id"] == sf1_b
        assert finals_after_1["team_b"]["id"] == sf2_a

        # Correct feeder #2 -> updates team_b_id ONLY, leaves team_a_id intact
        corr2 = client.patch(
            f"/api/v1/matches/{sf2_id}/result",
            headers=admin_headers,
            json={"winner_id": sf2_b, "score_a": 0, "score_b": 2, "reason": "Feeder 2 overturned"},
        )
        assert corr2.status_code == 200
        assert corr2.json()["next_match_updated"] is True
        finals_after_2 = client.get(f"/api/v1/matches/{finals_id}").json()
        assert finals_after_2["team_a"]["id"] == sf1_b
        assert finals_after_2["team_b"]["id"] == sf2_b

        # Mismatched slot (previous winner moved to wrong slot) rejects with 409 without partial write
    async with db_session_factory() as session:
        fin = (await session.execute(select(Match).where(Match.id == UUID(finals_id)))).scalar_one()
        fin.team_a_id, fin.team_b_id = fin.team_b_id, fin.team_a_id
        await session.commit()

    with TestClient(test_app) as client:
        bad_flip = client.patch(
            f"/api/v1/matches/{sf1_id}/result",
            headers=admin_headers,
            json={"winner_id": sf1_a, "score_a": 2, "score_b": 0, "reason": "Wrong slot occupant"},
        )
        assert bad_flip.status_code == 409

        sf1_state = client.get(f"/api/v1/matches/{sf1_id}").json()
        assert sf1_state["winner_id"] == sf1_b
        assert [e["event_type"] for e in sf1_state["events"]] == ["result_correction"]

        # Transaction rollback verification when commit fails inside service calls
    async with db_session_factory() as restore_session:
        fin_restore = (
            await restore_session.execute(select(Match).where(Match.id == UUID(finals_id)))
        ).scalar_one()
        fin_restore.team_a_id = UUID(sf1_b)
        fin_restore.team_b_id = UUID(sf2_b)
        await restore_session.commit()

    async with db_session_factory() as session:
        async def failing_commit():
            raise RuntimeError("Simulated DB commit failure")

        session.commit = failing_commit  # type: ignore[method-assign]

        with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
            await transition_match_status(
                session=session,
                match_id=UUID(finals_id),
                target_status="live",
                reason="Should roll back",
            )

        with pytest.raises(RuntimeError, match="Simulated DB commit failure"):
            await correct_match_result(
                session=session,
                match_id=UUID(sf1_id),
                winner_id=UUID(sf1_a),
                score_a=2,
                score_b=0,
                reason="Should roll back cleanly",
            )

    async with db_session_factory() as verify_session:
        fin_clean = (
            await verify_session.execute(select(Match).where(Match.id == UUID(finals_id)))
        ).scalar_one()
        assert fin_clean.status == "pending"
        assert str(fin_clean.team_a_id) == sf1_b

        sf1_clean = (
            await verify_session.execute(select(Match).where(Match.id == UUID(sf1_id)))
        ).scalar_one()
        assert str(sf1_clean.winner_id) == sf1_b

        sf1_events = list(
            (
                await verify_session.execute(
                    select(MatchEvent).where(MatchEvent.match_id == UUID(sf1_id))
                )
            )
            .scalars()
            .all()
        )
        assert len(sf1_events) == 1
