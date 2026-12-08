import pytest

from app.services.bracket_engine import compute_seeded_pairings

CODM_MAPS = [
    "Summit",
    "Hacienda",
    "Apocalypse",
    "Firing Range",
    "Coastal",
    "Raid",
    "Standoff",
]


async def _create_seeded_tournament(client, num_teams: int = 8) -> tuple[str, list[dict]]:
    resp = await client.post(
        "/api/v1/tournaments",
        json={
            "title": f"Test Cup {num_teams}",
            "game": "codm",
            "format": "single_elim",
            "map_pool": CODM_MAPS,
        },
    )
    assert resp.status_code == 201
    tournament_id = resp.json()["id"]

    teams = []
    for seed in range(1, num_teams + 1):
        team_resp = await client.post(
            f"/api/v1/tournaments/{tournament_id}/teams",
            json={
                "name": f"Team {seed}",
                "tag": f"T{seed}",
                "seed": seed,
            },
        )
        assert team_resp.status_code == 201
        teams.append(team_resp.json())

    return tournament_id, teams


def test_compute_seeded_pairings_standard_orders():
    assert compute_seeded_pairings(4) == [(1, 4), (2, 3)]
    assert compute_seeded_pairings(8) == [(1, 8), (4, 5), (2, 7), (3, 6)]
    pairings_16 = compute_seeded_pairings(16)
    assert len(pairings_16) == 8
    assert pairings_16[0] == (1, 16)
    assert pairings_16[4] == (2, 15)


@pytest.mark.asyncio
async def test_duplicate_seed_returns_409_conflict(client):
    resp = await client.post(
        "/api/v1/tournaments",
        json={
            "title": "Seed Conflict Cup",
            "game": "codm",
            "format": "single_elim",
            "map_pool": CODM_MAPS,
        },
    )
    tournament_id = resp.json()["id"]

    first = await client.post(
        f"/api/v1/tournaments/{tournament_id}/teams",
        json={"name": "Alpha", "tag": "ALP", "seed": 1},
    )
    assert first.status_code == 201

    duplicate = await client.post(
        f"/api/v1/tournaments/{tournament_id}/teams",
        json={"name": "Beta", "tag": "BET", "seed": 1},
    )
    assert duplicate.status_code == 409


@pytest.mark.asyncio
async def test_invalid_team_count_rejected_for_bracket_generation(client):
    tournament_id, _ = await _create_seeded_tournament(client, num_teams=5)
    resp = await client.post(f"/api/v1/tournaments/{tournament_id}/generate-bracket")
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_8_team_bracket_seeding_and_winner_advancement(client):
    tournament_id, teams = await _create_seeded_tournament(client, num_teams=8)
    team_by_seed = {t["seed"]: t["id"] for t in teams}

    gen_resp = await client.post(
        f"/api/v1/tournaments/{tournament_id}/generate-bracket",
        json={"best_of": 3},
    )
    assert gen_resp.status_code == 201
    bracket = gen_resp.json()
    assert bracket["total_rounds"] == 3
    assert bracket["total_matches"] == 7

    matches = bracket["matches"]
    r1 = [m for m in matches if m["round_number"] == 1]
    r2 = [m for m in matches if m["round_number"] == 2]
    r3 = [m for m in matches if m["round_number"] == 3]
    assert len(r1) == 4
    assert len(r2) == 2
    assert len(r3) == 1

    # Verify exact #1 vs #8, #4 vs #5, #2 vs #7, #3 vs #6 seeding in Round 1
    expected_r1_pairs = [
        (team_by_seed[1], team_by_seed[8]),
        (team_by_seed[4], team_by_seed[5]),
        (team_by_seed[2], team_by_seed[7]),
        (team_by_seed[3], team_by_seed[6]),
    ]
    actual_r1_pairs = [(m["team_a_id"], m["team_b_id"]) for m in r1]
    assert actual_r1_pairs == expected_r1_pairs

    # Verify tree links: QF1 & QF2 -> SF1, QF3 & QF4 -> SF2, SF1 & SF2 -> Finals
    sf1, sf2 = r2[0], r2[1]
    finals = r3[0]
    assert r1[0]["next_match_id"] == sf1["id"]
    assert r1[1]["next_match_id"] == sf1["id"]
    assert r1[2]["next_match_id"] == sf2["id"]
    assert r1[3]["next_match_id"] == sf2["id"]
    assert sf1["next_match_id"] == finals["id"]
    assert sf2["next_match_id"] == finals["id"]
    assert finals["next_match_id"] is None

    # Complete QF1 (#1 wins) -> advances to SF1 team_a_id
    qf1_complete = await client.post(
        f"/api/v1/matches/{r1[0]['id']}/complete",
        json={"winner_id": team_by_seed[1], "score_a": 2, "score_b": 0},
    )
    assert qf1_complete.status_code == 200
    assert qf1_complete.json()["advanced_to_match_id"] == sf1["id"]
    assert qf1_complete.json()["advanced_slot"] == "team_a_id"

    # Complete QF2 (#4 wins) -> advances to SF1 team_b_id
    qf2_complete = await client.post(
        f"/api/v1/matches/{r1[1]['id']}/complete",
        json={"winner_id": team_by_seed[4], "score_a": 2, "score_b": 1},
    )
    assert qf2_complete.status_code == 200
    assert qf2_complete.json()["advanced_to_match_id"] == sf1["id"]
    assert qf2_complete.json()["advanced_slot"] == "team_b_id"

    # Fetch tournament and assert SF1 has both teams populated
    t_detail = (await client.get(f"/api/v1/tournaments/{tournament_id}")).json()
    sf1_after = next(m for m in t_detail["matches"] if m["id"] == sf1["id"])
    assert sf1_after["team_a_id"] == team_by_seed[1]
    assert sf1_after["team_b_id"] == team_by_seed[4]

    # Invalid winner_id rejected (400), duplicate completion rejected (409)
    invalid_winner = await client.post(
        f"/api/v1/matches/{r1[2]['id']}/complete",
        json={"winner_id": team_by_seed[1]},
    )
    assert invalid_winner.status_code == 400

    re_complete = await client.post(
        f"/api/v1/matches/{r1[0]['id']}/complete",
        json={"winner_id": team_by_seed[1]},
    )
    assert re_complete.status_code == 409

    # Complete QF3, QF4, SF1, SF2, and Finals -> tournament becomes completed
    await client.post(
        f"/api/v1/matches/{r1[2]['id']}/complete",
        json={"winner_id": team_by_seed[2], "score_a": 2, "score_b": 0},
    )
    await client.post(
        f"/api/v1/matches/{r1[3]['id']}/complete",
        json={"winner_id": team_by_seed[3], "score_a": 2, "score_b": 1},
    )
    await client.post(
        f"/api/v1/matches/{sf1['id']}/complete",
        json={"winner_id": team_by_seed[1], "score_a": 2, "score_b": 0},
    )
    await client.post(
        f"/api/v1/matches/{sf2['id']}/complete",
        json={"winner_id": team_by_seed[2], "score_a": 2, "score_b": 1},
    )
    finals_complete = await client.post(
        f"/api/v1/matches/{finals['id']}/complete",
        json={"winner_id": team_by_seed[1], "score_a": 2, "score_b": 1},
    )
    assert finals_complete.status_code == 200
    assert finals_complete.json()["advanced_to_match_id"] is None

    final_state = (await client.get(f"/api/v1/tournaments/{tournament_id}")).json()
    assert final_state["status"] == "completed"
