import pytest

CODM_MAPS = [
    "Summit",
    "Hacienda",
    "Apocalypse",
    "Firing Range",
    "Coastal",
    "Raid",
    "Standoff",
]


async def _setup_match(client, best_of: int = 3) -> tuple[str, dict]:
    t_resp = await client.post(
        "/api/v1/tournaments",
        json={
            "title": f"Veto Test BO{best_of}",
            "game": "codm",
            "format": "single_elim",
            "map_pool": CODM_MAPS,
        },
    )
    assert t_resp.status_code == 201
    tournament_id = t_resp.json()["id"]

    for seed in range(1, 5):
        r = await client.post(
            f"/api/v1/tournaments/{tournament_id}/teams",
            json={"name": f"Squad {seed}", "tag": f"SQ{seed}", "seed": seed},
        )
        assert r.status_code == 201

    gen = await client.post(
        f"/api/v1/tournaments/{tournament_id}/generate-bracket",
        json={"best_of": best_of},
    )
    assert gen.status_code == 201
    r1_match = next(m for m in gen.json()["matches"] if m["round_number"] == 1 and m["match_number"] == 1)
    return tournament_id, r1_match


@pytest.mark.asyncio
async def test_bo3_veto_sequence_validation_and_auto_decider(client):
    tournament_id, match = await _setup_match(client, best_of=3)
    match_id = match["id"]
    team_a = match["team_a_id"]
    team_b = match["team_b_id"]

    # Out-of-turn submission on step 1 (Team B tries before Team A) -> 403 Forbidden
    out_of_turn = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_b, "action": "ban", "map_name": "Summit"},
    )
    assert out_of_turn.status_code == 403

    # Map not in pool -> 400 Bad Request
    unknown_map = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_a, "action": "ban", "map_name": "Nuketown"},
    )
    assert unknown_map.status_code == 400

    # Wrong action for step 1 (pick instead of ban) -> 400 Bad Request
    wrong_action = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_a, "action": "pick", "map_name": "Summit"},
    )
    assert wrong_action.status_code == 400

    # Step 1: Ban (A) - Summit
    s1 = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_a, "action": "ban", "map_name": "Summit"},
    )
    assert s1.status_code == 201
    assert s1.json()["veto_complete"] is False

    # Duplicate map submission on Step 2 -> 400 Bad Request
    dup_map = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_b, "action": "ban", "map_name": "Summit"},
    )
    assert dup_map.status_code == 400

    # Step 2: Ban (B) - Hacienda
    s2 = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_b, "action": "ban", "map_name": "Hacienda"},
    )
    assert s2.status_code == 201

    # Step 3: Pick (A) - Apocalypse
    s3 = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_a, "action": "pick", "map_name": "Apocalypse"},
    )
    assert s3.status_code == 201

    # Step 4: Pick (B) - Firing Range
    s4 = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_b, "action": "pick", "map_name": "Firing Range"},
    )
    assert s4.status_code == 201

    # Step 5: Ban (A) - Coastal
    s5 = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_a, "action": "ban", "map_name": "Coastal"},
    )
    assert s5.status_code == 201

    # Step 6: Ban (B) - Raid -> automatically persists Step 7 Decider (Standoff)
    s6 = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_b, "action": "ban", "map_name": "Raid"},
    )
    assert s6.status_code == 201
    body = s6.json()
    assert body["veto_complete"] is True
    assert len(body["recorded_steps"]) == 2
    assert body["recorded_steps"][0]["step_order"] == 6
    assert body["recorded_steps"][0]["action"] == "ban"
    assert body["recorded_steps"][0]["map_name"] == "Raid"
    assert body["recorded_steps"][1]["step_order"] == 7
    assert body["recorded_steps"][1]["action"] == "decider"
    assert body["recorded_steps"][1]["team_id"] is None
    assert body["recorded_steps"][1]["map_name"] == "Standoff"

    # Further submission after completed veto sequence -> 400 Bad Request
    after_done = await client.post(
        f"/api/v1/matches/{match_id}/veto",
        json={"team_id": team_a, "action": "ban", "map_name": "Standoff"},
    )
    assert after_done.status_code == 400

    # Verify deterministic replay via GET /tournaments/{id}
    detail = (await client.get(f"/api/v1/tournaments/{tournament_id}")).json()
    persisted_match = next(m for m in detail["matches"] if m["id"] == match_id)
    assert [v["action"] for v in persisted_match["vetoes"]] == [
        "ban",
        "ban",
        "pick",
        "pick",
        "ban",
        "ban",
        "decider",
    ]


@pytest.mark.asyncio
async def test_bo1_veto_sequence(client):
    _, match = await _setup_match(client, best_of=1)
    match_id = match["id"]
    team_a = match["team_a_id"]
    team_b = match["team_b_id"]

    steps = [
        (team_a, "Summit"),
        (team_b, "Hacienda"),
        (team_a, "Apocalypse"),
        (team_b, "Firing Range"),
        (team_a, "Coastal"),
        (team_b, "Raid"),
    ]
    last_resp = None
    for team_id, map_name in steps:
        last_resp = await client.post(
            f"/api/v1/matches/{match_id}/veto",
            json={"team_id": team_id, "action": "ban", "map_name": map_name},
        )
        assert last_resp.status_code == 201

    assert last_resp is not None
    payload = last_resp.json()
    assert payload["veto_complete"] is True
    assert payload["recorded_steps"][1]["action"] == "decider"
    assert payload["recorded_steps"][1]["map_name"] == "Standoff"
