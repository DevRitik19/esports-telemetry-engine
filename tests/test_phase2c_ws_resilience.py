import json
import shutil
import subprocess
from pathlib import Path
from uuid import UUID

from starlette.testclient import TestClient


def _find_node_binary() -> str:
    found = shutil.which("node")
    if found:
        return found
    win_default = Path(r"C:\Program Files\nodejs\node.exe")
    if win_default.exists():
        return str(win_default)
    raise FileNotFoundError("Node.js runtime not found for portal.js resilience test.")


def _bootstrap_h2h(
    client: TestClient,
    admin_headers: dict[str, str],
    *,
    game_title: str = "codm",
) -> tuple[str, dict, dict, dict]:
    t_resp = client.post(
        "/api/v1/tournaments",
        headers=admin_headers,
        json={"title": "Phase 2C Resilience Cup", "game_title": game_title},
    )
    assert t_resp.status_code == 201
    t_id = t_resp.json()["id"]

    for seed in range(1, 5):
        r = client.post(
            f"/api/v1/tournaments/{t_id}/teams",
            headers=admin_headers,
            json={"name": f"Team {seed}", "tag": f"TM{seed}", "seed": seed},
        )
        assert r.status_code == 201

    gen = client.post(
        f"/api/v1/tournaments/{t_id}/generate-bracket",
        headers=admin_headers,
        json={"best_of": 3},
    )
    assert gen.status_code == 201
    matches = gen.json()["matches"]
    sf1 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 1)
    sf2 = next(m for m in matches if m["round_number"] == 1 and m["match_number"] == 2)
    finals = next(m for m in matches if m["round_number"] == 2 and m["match_number"] == 1)
    return t_id, sf1, sf2, finals


def test_ws_event_ids_are_stable_and_lifecycle_corrections_broadcast(
    test_app,
    admin_headers,
):
    with TestClient(test_app) as client:
        t_id, sf1, _, finals = _bootstrap_h2h(client, admin_headers, game_title="codm")
        m1_id = sf1["id"]
        team_a = sf1["team_a_id"]
        team_b = sf1["team_b_id"]

        with (
            client.websocket_connect(f"/ws/matches/{m1_id}") as ws_match,
            client.websocket_connect(f"/ws/tournaments/{t_id}") as ws_tournament,
        ):
            # 1 & 3. Status update emits match_status_updated with persisted MatchEvent.id
            live_resp = client.patch(
                f"/api/v1/matches/{m1_id}/status",
                headers=admin_headers,
                json={"status": "live", "reason": "Stage ready", "actor_label": "Ref Desk"},
            )
            assert live_resp.status_code == 200
            status_ev_id = live_resp.json()["event"]["id"]

            m_status_msg = ws_match.receive_json()
            t_status_msg = ws_tournament.receive_json()
            assert m_status_msg["event_type"] == "match_status_updated"
            assert m_status_msg["event_id"] == status_ev_id
            assert t_status_msg["event_id"] == status_ev_id
            assert m_status_msg["data"]["previous_status"] == "pending"
            assert m_status_msg["data"]["new_status"] == "live"
            assert m_status_msg["data"]["reason"] == "Stage ready"
            assert m_status_msg["data"]["actor_label"] == "Ref Desk"
            assert "ADMIN_API_KEY" not in json.dumps(m_status_msg)
            assert admin_headers["X-Admin-Key"] not in json.dumps(m_status_msg)

            # 2. Veto and score events carry stable persisted IDs matching DB/REST IDs
            veto_resp = client.post(
                f"/api/v1/matches/{m1_id}/veto",
                headers=admin_headers,
                json={"team_id": team_a, "action": "ban", "map_name": "Summit"},
            )
            assert veto_resp.status_code == 201
            veto_step_id = veto_resp.json()["recorded_steps"][0]["id"]
            m_veto_msg = ws_match.receive_json()
            t_veto_msg = ws_tournament.receive_json()
            assert m_veto_msg["event_type"] == "veto_update"
            assert m_veto_msg["event_id"] == veto_step_id
            assert t_veto_msg["event_id"] == veto_step_id

            score_resp = client.post(
                f"/api/v1/matches/{m1_id}/events",
                headers=admin_headers,
                json={
                    "game_number": 1,
                    "event_type": "score_update",
                    "payload": {"mode": "Hardpoint", "score_a": 250, "score_b": 170},
                    "series_score_a": 1,
                    "series_score_b": 0,
                },
            )
            assert score_resp.status_code == 201
            persisted_score_id = score_resp.json()["id"]
            m_score_msg = ws_match.receive_json()
            t_score_msg = ws_tournament.receive_json()
            assert m_score_msg["event_type"] == "score_update"
            assert m_score_msg["event_id"] == persisted_score_id
            assert t_score_msg["event_id"] == persisted_score_id
            assert m_score_msg["data"]["event_id"] == persisted_score_id

            # Complete match emits match_completed with valid UUID event_id shared across rooms
            comp_resp = client.post(
                f"/api/v1/matches/{m1_id}/complete",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 0},
            )
            assert comp_resp.status_code == 200
            m_comp_msg = ws_match.receive_json()
            t_comp_msg = ws_tournament.receive_json()
            assert m_comp_msg["event_type"] == "match_completed"
            assert UUID(m_comp_msg["event_id"])
            assert m_comp_msg["event_id"] == t_comp_msg["event_id"]

            # Repeated completion attempt must reject with 409 without duplicate broadcast
            repeat_comp = client.post(
                f"/api/v1/matches/{m1_id}/complete",
                headers=admin_headers,
                json={"winner_id": team_a, "score_a": 2, "score_b": 0},
            )
            assert repeat_comp.status_code == 409

            # 4. Result correction emits result_corrected with persisted MatchEvent.id and snapshots
            corr_resp = client.patch(
                f"/api/v1/matches/{m1_id}/result",
                headers=admin_headers,
                json={
                    "winner_id": team_b,
                    "score_a": 1,
                    "score_b": 2,
                    "reason": "Rule violation reversal",
                    "actor_label": "Tournament Head",
                },
            )
            assert corr_resp.status_code == 200
            corr_ev_id = corr_resp.json()["event"]["id"]

            m_corr_msg = ws_match.receive_json()
            t_corr_msg = ws_tournament.receive_json()
            assert m_corr_msg["event_type"] == "result_corrected"
            assert m_corr_msg["event_id"] == corr_ev_id
            assert t_corr_msg["event_id"] == corr_ev_id
            assert m_corr_msg["data"]["before"]["winner_id"] == team_a
            assert m_corr_msg["data"]["after"]["winner_id"] == team_b
            assert m_corr_msg["data"]["next_match_updated"] is True
            assert m_corr_msg["data"]["next_match_id"] == finals["id"]
            assert m_corr_msg["data"]["reason"] == "Rule violation reversal"
            assert admin_headers["X-Admin-Key"] not in json.dumps(m_corr_msg)


def test_failed_commit_produces_no_websocket_broadcast(
    test_app,
    admin_headers,
    monkeypatch,
):
    with TestClient(test_app) as client:
        _, sf1, _, _ = _bootstrap_h2h(client, admin_headers, game_title="codm")
        m1_id = sf1["id"]

        with client.websocket_connect(f"/ws/matches/{m1_id}") as ws_match:
            published_calls: list[str] = []
            orig_pub = test_app.state.redis_pubsub.publish_match_event

            async def spy_publish(match_id, event):
                published_calls.append(event.event_type)
                return await orig_pub(match_id, event)

            monkeypatch.setattr(test_app.state.redis_pubsub, "publish_match_event", spy_publish)

            # Force DB commit failure inside create_match_event and transition_match_status
            from sqlalchemy.ext.asyncio import AsyncSession

            async def broken_commit(self):
                raise RuntimeError("Simulated commit outage")

            monkeypatch.setattr(AsyncSession, "commit", broken_commit)

            try:
                client.post(
                    f"/api/v1/matches/{m1_id}/events",
                    headers=admin_headers,
                    json={"game_number": 1, "event_type": "score_update", "payload": {"score_a": 1, "score_b": 0}},
                )
            except RuntimeError:
                pass

            try:
                client.patch(
                    f"/api/v1/matches/{m1_id}/status",
                    headers=admin_headers,
                    json={"status": "live"},
                )
            except RuntimeError:
                pass

            team_a = sf1["team_a_id"]
            try:
                client.post(
                    f"/api/v1/matches/{m1_id}/veto",
                    headers=admin_headers,
                    json={"team_id": team_a, "action": "ban", "map_name": "Summit"},
                )
            except RuntimeError:
                pass

            assert published_calls == []
            # Send a control check: queue still has zero broadcasts and rolled-back veto wasn't persisted
            monkeypatch.undo()
            detail_after_rollback = client.get(f"/api/v1/matches/{m1_id}")
            assert detail_after_rollback.status_code == 200
            assert detail_after_rollback.json()["vetoes"] == []
            valid_live = client.patch(
                f"/api/v1/matches/{m1_id}/status",
                headers=admin_headers,
                json={"status": "live", "reason": "After recovery"},
            )
            assert valid_live.status_code == 200
            received = ws_match.receive_json()
            assert received["event_type"] == "match_status_updated"
            assert received["event_id"] == valid_live.json()["event"]["id"]


def test_portal_js_deduplication_room_switching_and_reconnect_hydration():
    node_bin = _find_node_binary()
    portal_path = Path("app/static/js/portal.js").resolve().as_posix()

    js_harness = f"""
const assert = require("assert");

function makeMockElement() {{
  return {{
    classList: {{
      _set: new Set(),
      add(c) {{ this._set.add(c); }},
      remove(c) {{ this._set.delete(c); }},
      toggle(c, force) {{
        if (force === undefined) {{
          this._set.has(c) ? this._set.delete(c) : this._set.add(c);
        }} else if (force) {{
          this._set.add(c);
        }} else {{
          this._set.delete(c);
        }}
      }},
      contains(c) {{ return this._set.has(c); }},
    }},
    style: {{}},
    dataset: {{}},
    innerHTML: "",
    textContent: "",
    value: "",
    disabled: false,
    className: "",
    addEventListener() {{}},
  }};
}}

const elements = new Map();
global.document = {{
  getElementById(id) {{
    if (!elements.has(id)) elements.set(id, makeMockElement());
    return elements.get(id);
  }},
  querySelectorAll() {{ return []; }},
  createElement() {{ return makeMockElement(); }},
  addEventListener() {{}},
}};
global.window = {{ confirm: () => true }};
global.location = {{ protocol: "http:", host: "127.0.0.1:8000" }};

const sockets = [];
class MockWebSocket {{
  constructor(url) {{
    this.url = url;
    this.readyState = 0; // CONNECTING
    this.closed = false;
    sockets.push(this);
  }}
  triggerOpen() {{
    this.readyState = 1; // OPEN
    if (this.onopen) return this.onopen();
  }}
  triggerMessage(obj) {{
    if (this.onmessage) return this.onmessage({{ data: JSON.stringify(obj) }});
  }}
  triggerClose() {{
    this.readyState = 3; // CLOSED
    this.closed = true;
    if (this.onclose) return this.onclose();
  }}
  close() {{
    this.readyState = 3;
    this.closed = true;
  }}
}}
global.WebSocket = MockWebSocket;

const fetchCalls = [];
let matchDetailFixture = null;
let tournamentDetailFixture = null;

global.fetch = async (url) => {{
  fetchCalls.push(url);
  if (url.startsWith("/api/v1/matches/")) {{
    return {{ ok: true, json: async () => matchDetailFixture }};
  }}
  if (url.startsWith("/api/v1/tournaments/")) {{
    return {{ ok: true, json: async () => tournamentDetailFixture }};
  }}
  return {{ ok: false, json: async () => ({{}}) }};
}};

const portal = require({json.dumps(portal_path)});
portal.cacheElements();

(async () => {{
  const t1 = {{
    id: "t-1",
    title: "CODM Major",
    game_title: "codm",
    format_type: "head_to_head",
    veto_enabled: true,
    status: "active",
    teams: [
      {{ id: "a1", name: "Alpha", tag: "ALP", seed: 1 }},
      {{ id: "b1", name: "Bravo", tag: "BRV", seed: 2 }},
    ],
    matches: [
      {{ id: "m-1", tournament_id: "t-1", round_number: 1, match_number: 1, best_of: 3, status: "pending", team_a_id: "a1", team_b_id: "b1", score_a: 0, score_b: 0, vetoes: [] }},
      {{ id: "m-2", tournament_id: "t-1", round_number: 1, match_number: 2, best_of: 3, status: "pending", team_a_id: "a1", team_b_id: "b1", score_a: 0, score_b: 0, vetoes: [] }},
    ],
    lobbies: [],
    standings: [],
  }};
  tournamentDetailFixture = JSON.parse(JSON.stringify(t1));
  matchDetailFixture = {{
    id: "m-1",
    tournament_id: "t-1",
    status: "live",
    score_a: 1,
    score_b: 0,
    winner_id: null,
    vetoes: [],
    events: [
      {{ id: "persisted-ev-1", match_id: "m-1", game_number: 1, event_type: "score_update", payload: {{ mode: "Hardpoint", score_a: 250, score_b: 190 }}, created_at: "2026-12-10T10:00:00Z" }},
    ],
  }};
  portal.state.tournaments = [t1];

  // 1. Select tournament -> subscribes to selected match (m-1), hydrates REST /matches/m-1
  await portal.selectTournament("t-1", true);
  assert.strictEqual(sockets.length, 1);
  assert.strictEqual(sockets[0].url, "ws://127.0.0.1:8000/ws/matches/m-1");
  await sockets[0].triggerOpen();
  assert(fetchCalls.includes("/api/v1/matches/m-1"), "Initial open must hydrate match detail");
  assert(portal.isEventSeen("persisted-ev-1"), "Hydrated persisted event ID must be recorded as seen");
  assert.strictEqual(portal.state.activeTournament.matches[0].score_a, 1);

  // 2. Duplicate event_id ignored on WS message; fresh event_id accepted once
  const beforeCount = (portal.state.matchEventsByMatchId.get("m-1") || []).length;
  await sockets[0].triggerMessage({{
    event_id: "persisted-ev-1",
    event_type: "score_update",
    match_id: "m-1",
    tournament_id: "t-1",
    timestamp: new Date().toISOString(),
    data: {{ event_id: "persisted-ev-1", game_number: 1, payload: {{ mode: "Hardpoint", score_a: 250, score_b: 190 }}, score_a: 1, score_b: 0 }},
  }});
  assert.strictEqual((portal.state.matchEventsByMatchId.get("m-1") || []).length, beforeCount, "Duplicate event_id must be ignored");

  // Server persists & commits ws-ev-2 before broadcasting it
  const ev2Record = {{ id: "ws-ev-2", match_id: "m-1", game_number: 1, event_type: "status_change", payload: {{ previous_status: "live", new_status: "paused", reason: "Tech pause" }}, created_at: new Date().toISOString() }};
  matchDetailFixture.status = "paused";
  matchDetailFixture.events.push(ev2Record);
  await sockets[0].triggerMessage({{
    event_id: "ws-ev-2",
    event_type: "match_status_updated",
    match_id: "m-1",
    tournament_id: "t-1",
    timestamp: new Date().toISOString(),
    data: {{ event_id: "ws-ev-2", previous_status: "live", new_status: "paused", reason: "Tech pause" }},
  }});
  assert(portal.isEventSeen("ws-ev-2"));
  assert.strictEqual((portal.state.matchEventsByMatchId.get("m-1") || []).length, beforeCount + 1);

  // Repeating ws-ev-2 is ignored without triggering extra fetches or duplicate events
  const callsBeforeDup = fetchCalls.length;
  await sockets[0].triggerMessage({{
    event_id: "ws-ev-2",
    event_type: "match_status_updated",
    match_id: "m-1",
    tournament_id: "t-1",
    timestamp: new Date().toISOString(),
    data: {{ event_id: "ws-ev-2", previous_status: "live", new_status: "paused", reason: "Tech pause" }},
  }});
  assert.strictEqual(fetchCalls.length, callsBeforeDup, "Duplicate event_id must skip redundant hydration");
  assert.strictEqual((portal.state.matchEventsByMatchId.get("m-1") || []).length, beforeCount + 1);

  // 3. Bound check on seenEventIds (max 300)
  for (let i = 0; i < 320; i++) {{
    portal.recordSeenEvent("bounded-" + i);
  }}
  assert(portal.state.seenEventIds.size <= 300, "seenEventIds must remain bounded");

  // 4. Switching matches closes previous WS & leaves ONLY 1 active subscription
  portal.state.selectedMatchId = "m-2";
  matchDetailFixture = {{ id: "m-2", tournament_id: "t-1", status: "live", score_a: 0, score_b: 0, winner_id: null, vetoes: [], events: [] }};
  portal.connectTelemetryWs("match", "m-2");
  assert.strictEqual(sockets[0].closed, true, "Previous match WebSocket must be closed");
  assert.strictEqual(sockets.length, 2);
  assert.strictEqual(sockets[1].url, "ws://127.0.0.1:8000/ws/matches/m-2");
  const openSockets = sockets.filter((s) => !s.closed);
  assert.strictEqual(openSockets.length, 1, "Only one active WebSocket must remain");
  assert.strictEqual(portal.state.wsRoomKey, "match:m-2");

  // Stale callback from closed socket[0] cannot trigger reconnect or mutate state
  sockets[0].onclose();
  assert.strictEqual(portal.state.wsRoomKey, "match:m-2");
  assert.strictEqual(portal.state.wsReconnectAttempts, 0);

  // 5. Unexpected disconnect triggers exponential backoff reconnect and REST hydration
  assert.strictEqual(portal.computeWsReconnectDelay(0), 1000);
  assert.strictEqual(portal.computeWsReconnectDelay(1), 2000);
  assert.strictEqual(portal.computeWsReconnectDelay(2), 4000);
  assert.strictEqual(portal.computeWsReconnectDelay(5), 16000);

  fetchCalls.length = 0;
  sockets[1].triggerClose();
  assert.strictEqual(portal.state.wsReconnectAttempts, 1);
  assert.strictEqual(portal.el.wsStatusText.textContent, "RECONNECTING");

  // Wait slightly over 1000ms for backoff timer to fire socket[2]
  await new Promise((res) => setTimeout(res, 1150));
  assert.strictEqual(sockets.length, 3, "Backoff reconnect must open socket[2]");
  assert.strictEqual(sockets[2].url, "ws://127.0.0.1:8000/ws/matches/m-2");
  await sockets[2].triggerOpen();
  assert.strictEqual(portal.state.wsReconnectAttempts, 0, "Successful reconnect resets retry counter");
  assert.strictEqual(portal.el.wsStatusText.textContent, "ONLINE");
  assert(fetchCalls.includes("/api/v1/matches/m-2"), "Reconnect must trigger REST hydration for match");
  assert(fetchCalls.includes("/api/v1/tournaments/t-1"), "Reconnect must also hydrate tournament overview");

  // 6. Eviction secondary guard + fast match-switch & slow REST vs newer WS guards
  portal.state.matchEventsByMatchId.set("m-1", [{{ id: "retained-ev-1", event_id: "retained-ev-1", game_number: 1, event_type: "score_update", payload: {{}} }}]);
  // Force eviction of retained-ev-1 from seenEventIds if present
  for (let i = 0; i < 310; i++) portal.recordSeenEvent("evict-pad-" + i);
  assert(!portal.state.seenEventIds.has("retained-ev-1"), "retained-ev-1 should not be in bounded Set");
  // Restore active tournament to t-1 containing m-1
  portal.state.activeTournament = {{ id: "t-1", format_type: "head_to_head", matches: [{{ id: "m-1", status: "in_progress", score_a: 0, score_b: 0, vetoes: [] }}, {{ id: "m-2", status: "live", score_a: 0, score_b: 0, vetoes: [] }}] }};
  assert(portal.isEventSeen("retained-ev-1", "m-1"), "Retained match event must still block duplicates after Set eviction");

  // Event processing failure in onmessage must leave event_id unseen for retry, then retry marks it seen
  const errSocket = sockets[2];
  const savedActive = portal.state.activeTournament;
  portal.state.selectedMatchId = "m-2";
  portal.state.tournaments = [{{ id: "t-1", title: "CODM Major", game_title: "codm", format_type: "head_to_head", matches: savedActive.matches }}];
  tournamentDetailFixture = portal.state.tournaments[0];
  matchDetailFixture = {{ id: "m-2", tournament_id: "t-1", status: "in_progress", score_a: 2, score_b: 1, winner_id: null, vetoes: [], events: [{{ id: "retryable-ev-99", match_id: "m-2", game_number: 1, event_type: "score_update", payload: {{ score_a: 2, score_b: 1 }} }}] }};
  const origEventsSet = portal.state.matchEventsByMatchId.set.bind(portal.state.matchEventsByMatchId);
  portal.state.matchEventsByMatchId.set = () => {{ throw new Error("Simulated mid-apply failure"); }};
  await errSocket.triggerMessage({{
    event_id: "retryable-ev-99",
    event_type: "score_update",
    match_id: "m-2",
    tournament_id: "t-1",
    timestamp: new Date().toISOString(),
    data: {{ event_id: "retryable-ev-99", score_a: 2, score_b: 1 }},
  }});
  assert(!portal.isEventSeen("retryable-ev-99", "m-2"), "Event whose application aborted must not be marked seen");
  portal.state.matchEventsByMatchId.set = origEventsSet;
  await errSocket.triggerMessage({{
    event_id: "retryable-ev-99",
    event_type: "score_update",
    match_id: "m-2",
    tournament_id: "t-1",
    timestamp: new Date().toISOString(),
    data: {{ event_id: "retryable-ev-99", score_a: 2, score_b: 1 }},
  }});
  assert(portal.isEventSeen("retryable-ev-99", "m-2"), "Retried event must succeed and be marked seen after application");

  // Slow older REST snapshot must not overwrite newer WS state
  let resolveSlowFetch;
  const origFetch = global.fetch;
  global.fetch = async (url) => {{
    fetchCalls.push(url);
    if (url === "/api/v1/matches/m-2") {{
      return new Promise((res) => {{
        resolveSlowFetch = () => res({{
          ok: true,
          json: async () => ({{ id: "m-2", tournament_id: "t-1", status: "pending", score_a: 0, score_b: 0, winner_id: null, vetoes: [], events: [] }}),
        }});
      }});
    }}
    return origFetch(url);
  }};
  const slowHydrationPromise = portal.hydrateActiveMatch("m-2");
  await new Promise((r) => setTimeout(r, 15));
  portal.applyWsMatchState({{
    event_id: "ws-comp-m2",
    event_type: "match_completed",
    match_id: "m-2",
    tournament_id: "t-1",
    data: {{ winner_id: "team-x", score_a: 2, score_b: 0 }},
  }});
  resolveSlowFetch();
  const slowResult = await slowHydrationPromise;
  assert.strictEqual(slowResult, null, "Older REST snapshot must not overwrite newer WS state");
  const m2After = portal.state.activeTournament.matches.find((m) => m.id === "m-2");
  assert.strictEqual(m2After.status, "completed", "Newer WS status must remain intact");
  assert.strictEqual(m2After.score_a, 2, "Newer WS score_a must remain intact");

  // Fast match switch ignores delayed previous match hydration
  global.fetch = async (url) => {{
    if (url === "/api/v1/matches/m-1") {{
      await new Promise((r) => setTimeout(r, 30));
      return {{ ok: true, json: async () => ({{ id: "m-1", tournament_id: "t-1", status: "completed", score_a: 2, score_b: 1, winner_id: "team-a", vetoes: [], events: [] }}) }};
    }}
    return origFetch(url);
  }};
  portal.state.selectedMatchId = "m-1";
  const m1HydratePromise = portal.hydrateActiveMatch("m-1");
  portal.state.selectedMatchId = "m-2";
  const lateM1Result = await m1HydratePromise;
  assert.strictEqual(lateM1Result, null, "Late hydration for previous match m-1 must be discarded after switching to m-2");
  const m1Local = portal.state.activeTournament.matches.find((m) => m.id === "m-1");
  assert.strictEqual(m1Local.status, "in_progress", "Switched-away match state must not mutate active view");
  global.fetch = origFetch;

  // 7. Switching tournament resets seenEventIds cleanly
  tournamentDetailFixture = {{ id: "t-2", title: "BGMI Cup", game_title: "bgmi", format_type: "battle_royale", lobbies: [], standings: [], teams: [] }};
  portal.state.tournaments.push(tournamentDetailFixture);
  await portal.selectTournament("t-2", true);
  assert.strictEqual(portal.state.seenScopeTournamentId, "t-2");
  assert(!portal.isEventSeen("ws-ev-2"), "Tournament switch must reset seenEventIds scope");
  assert.strictEqual(sockets[2].closed, true, "Previous match socket closed on tournament switch");
  assert.strictEqual(portal.state.wsRoomKey, "tournament:t-2");

  portal.closeActiveWebSocket();
  console.log("PORTAL_JS_RESILIENCE_OK");
}})().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
"""

    proc = subprocess.run(
        [node_bin, "-e", js_harness],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert proc.returncode == 0, f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "PORTAL_JS_RESILIENCE_OK" in proc.stdout


def test_portal_js_review_hardening_eviction_stale_generation_and_tournament_switch():
    node_bin = _find_node_binary()
    portal_path = Path("app/static/js/portal.js").resolve().as_posix()

    js_harness = f"""
const assert = require("assert");

function makeMockElement() {{
  return {{
    classList: {{
      _set: new Set(),
      add(c) {{ this._set.add(c); }},
      remove(c) {{ this._set.delete(c); }},
      toggle(c, force) {{
        if (force === undefined) {{
          this._set.has(c) ? this._set.delete(c) : this._set.add(c);
        }} else if (force) {{
          this._set.add(c);
        }} else {{
          this._set.delete(c);
        }}
      }},
      contains(c) {{ return this._set.has(c); }},
    }},
    style: {{}},
    dataset: {{}},
    innerHTML: "",
    textContent: "",
    value: "",
    disabled: false,
    className: "",
    addEventListener() {{}},
  }};
}}

const elements = new Map();
global.document = {{
  getElementById(id) {{
    if (!elements.has(id)) elements.set(id, makeMockElement());
    return elements.get(id);
  }},
  querySelectorAll() {{ return []; }},
  createElement() {{ return makeMockElement(); }},
  addEventListener() {{}},
}};
global.window = {{ confirm: () => true }};
global.location = {{ protocol: "http:", host: "127.0.0.1:8000" }};

const sockets = [];
class MockWebSocket {{
  constructor(url) {{
    this.url = url;
    this.readyState = 0;
    this.closed = false;
    sockets.push(this);
  }}
  triggerOpen() {{
    this.readyState = 1;
    if (this.onopen) return this.onopen();
  }}
  triggerMessage(obj) {{
    if (this.onmessage) return this.onmessage({{ data: JSON.stringify(obj) }});
  }}
  close() {{
    this.readyState = 3;
    this.closed = true;
  }}
}}
global.WebSocket = MockWebSocket;

let fetchHandler = async () => ({{ ok: false, json: async () => ({{}}) }});
global.fetch = (url) => fetchHandler(url);

const portal = require({json.dumps(portal_path)});
portal.cacheElements();

(async () => {{
  const t1Base = {{
    id: "t-1",
    title: "CODM Major",
    game_title: "codm",
    format_type: "head_to_head",
    veto_enabled: true,
    status: "live",
    teams: [
      {{ id: "a1", name: "Alpha", tag: "ALP", seed: 1 }},
      {{ id: "b1", name: "Bravo", tag: "BRV", seed: 2 }},
    ],
    matches: [
      {{
        id: "m-1",
        tournament_id: "t-1",
        round_number: 1,
        match_number: 1,
        best_of: 3,
        status: "in_progress",
        team_a_id: "a1",
        team_b_id: "b1",
        score_a: 1,
        score_b: 0,
        vetoes: [{{ id: "m1-veto-1", step_order: 1, team_id: "a1", action: "ban", map_name: "Summit" }}],
      }},
      {{
        id: "m-2",
        tournament_id: "t-1",
        round_number: 1,
        match_number: 2,
        best_of: 3,
        status: "pending",
        team_a_id: "a1",
        team_b_id: "b1",
        score_a: 0,
        score_b: 0,
        vetoes: [],
      }},
    ],
    lobbies: [],
    standings: [],
  }};
  const t2Base = {{
    id: "t-2",
    title: "FIFA Cup",
    game_title: "fifa",
    format_type: "head_to_head",
    veto_enabled: false,
    status: "live",
    teams: [
      {{ id: "f1", name: "Striker", tag: "STR", seed: 1 }},
      {{ id: "f2", name: "Keeper", tag: "KPR", seed: 2 }},
    ],
    matches: [
      {{ id: "m-f1", tournament_id: "t-2", round_number: 1, match_number: 1, best_of: 1, status: "live", team_a_id: "f1", team_b_id: "f2", score_a: 0, score_b: 0, vetoes: [] }},
    ],
    lobbies: [],
    standings: [],
  }};

  let m1Rest = {{
    id: "m-1",
    tournament_id: "t-1",
    status: "in_progress",
    score_a: 1,
    score_b: 0,
    winner_id: null,
    vetoes: [{{ id: "m1-veto-1", step_order: 1, team_id: "a1", action: "ban", map_name: "Summit" }}],
    events: [{{ id: "m1-old-ev", match_id: "m-1", game_number: 1, event_type: "score_update", payload: {{ score_a: 1, score_b: 0 }}, created_at: "2026-12-10T10:00:00Z" }}],
  }};

  portal.state.tournaments = [t1Base, t2Base];
  fetchHandler = async (url) => {{
    if (url === "/api/v1/tournaments/t-1") return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }};
    if (url === "/api/v1/tournaments/t-2") return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t2Base)) }};
    if (url === "/api/v1/matches/m-1") return {{ ok: true, json: async () => JSON.parse(JSON.stringify(m1Rest)) }};
    return {{ ok: false, json: async () => ({{}}) }};
  }};

  await portal.selectTournament("t-1", true);
  await sockets[0].triggerOpen();

  // 1. Bounded per-match + veto deduplication survives global 300-ID FIFO eviction & tournament refresh
  portal.recordSeenEvent("m1-veto-1", "m-1", "t-1");
  for (let i = 0; i < 325; i++) {{
    portal.recordSeenEvent("m2-noise-" + i, "m-2", "t-1");
  }}
  assert(portal.state.seenEventIds.size <= 300, "Global seenEventIds Set must remain bounded to 300");
  assert(portal.state.seenIdsByMatchId.get("m-2").set.size <= 100, "Per-match ring must stay bounded to 100");
  assert(!portal.state.seenEventIds.has("m1-old-ev"), "Old ID should be evicted from global Set");
  // Same-tournament refresh returns /tournaments/t-1 without .events, yet m-1 retains event history and dedupe protection
  await portal.selectTournament("t-1", false, false);
  const m1Refreshed = portal.state.activeTournament.matches.find((m) => m.id === "m-1");
  assert.strictEqual((m1Refreshed.events || []).length, 1, "Same-tournament refresh must preserve retained Match.events history");
  assert(portal.isEventSeen("m1-old-ev", "m-1"), "Evicted MatchEvent ID must still be blocked for m-1 after tournament refresh");
  assert(portal.isEventSeen("m1-veto-1", "m-1"), "Evicted MapVeto ID must still be blocked for m-1");
  assert(!portal.isEventSeen("unrelated-fresh-ev", "m-1"), "Unrelated fresh event ID must NOT be treated as duplicate");

  // Re-delivery via WS of evicted MatchEvent & MapVeto IDs must be ignored without extra fetches
  let postEvictFetches = 0;
  const savedHandler = fetchHandler;
  fetchHandler = async (url) => {{ postEvictFetches += 1; return savedHandler(url); }};
  await sockets[0].triggerMessage({{ event_id: "m1-old-ev", event_type: "score_update", match_id: "m-1", tournament_id: "t-1", timestamp: new Date().toISOString(), data: {{ score_a: 1, score_b: 0 }} }});
  await sockets[0].triggerMessage({{ event_id: "m1-veto-1", event_type: "veto_update", match_id: "m-1", tournament_id: "t-1", timestamp: new Date().toISOString(), data: {{ step_order: 1, action: "ban", map_name: "Summit" }} }});
  assert.strictEqual(postEvictFetches, 0, "Re-delivered evicted MatchEvent & MapVeto IDs must be skipped before network fetches");
  fetchHandler = savedHandler;

  // 2. Stale-event reconciliation handling: failed HTTP, network throw, match switch, retry recovery, and success
  const oldTs = new Date(Date.now() - 60000).toISOString();

  // 2a. Stale event + failed HTTP response -> must NOT mark seen, must clean inFlight, must stay retryable
  fetchHandler = async (url) => {{
    if (url === "/api/v1/matches/m-1") return {{ ok: false, status: 500, json: async () => ({{}}) }};
    return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }};
  }};
  await sockets[0].triggerMessage({{ event_id: "stale-http-fail", event_type: "score_update", match_id: "m-1", tournament_id: "t-1", timestamp: oldTs, data: {{ score_a: 0, score_b: 0 }} }});
  assert(!portal.isEventSeen("stale-http-fail", "m-1"), "Stale event must NOT be marked seen after HTTP 500");
  assert(!portal.state.inFlightEventIds.has("stale-http-fail"), "inFlightEventIds must be cleaned up after HTTP 500");

  // 2b. Stale event + thrown fetch error -> must NOT mark seen, must clean inFlight, must stay retryable
  fetchHandler = async (url) => {{
    if (url === "/api/v1/matches/m-1") throw new Error("Network timeout");
    return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }};
  }};
  await sockets[0].triggerMessage({{ event_id: "stale-net-throw", event_type: "score_update", match_id: "m-1", tournament_id: "t-1", timestamp: oldTs, data: {{ score_a: 0, score_b: 0 }} }});
  assert(!portal.isEventSeen("stale-net-throw", "m-1"), "Stale event must NOT be marked seen after fetch throw");
  assert(!portal.state.inFlightEventIds.has("stale-net-throw"), "inFlightEventIds must be cleaned up after fetch throw");

  // 2c. Stale event + match switch during hydration -> discarded, NOT marked seen
  let resolveStaleSwitchFetch;
  fetchHandler = async (url) => {{
    if (url === "/api/v1/matches/m-1") {{
      return new Promise((res) => {{
        resolveStaleSwitchFetch = () => res({{ ok: true, json: async () => JSON.parse(JSON.stringify(m1Rest)) }});
      }});
    }}
    return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }};
  }};
  const staleSwitchPromise = sockets[0].triggerMessage({{ event_id: "stale-match-switch", event_type: "score_update", match_id: "m-1", tournament_id: "t-1", timestamp: oldTs, data: {{ score_a: 0, score_b: 0 }} }});
  await new Promise((r) => setTimeout(r, 10));
  portal.state.selectedMatchId = "m-2";
  resolveStaleSwitchFetch();
  await staleSwitchPromise;
  assert(!portal.isEventSeen("stale-match-switch", "m-1"), "Stale event must NOT be marked seen if match switched during hydration");
  assert(!portal.state.inFlightEventIds.has("stale-match-switch"), "inFlightEventIds must be cleaned up after match switch");
  portal.state.selectedMatchId = "m-1";

  // 2d & 2e. Retry stale-http-fail & fresh stale-ok after hydration recovers -> both marked seen cleanly
  fetchHandler = async (url) => {{
    if (url === "/api/v1/matches/m-1") return {{ ok: true, json: async () => JSON.parse(JSON.stringify(m1Rest)) }};
    return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }};
  }};
  await sockets[0].triggerMessage({{ event_id: "stale-http-fail", event_type: "score_update", match_id: "m-1", tournament_id: "t-1", timestamp: oldTs, data: {{ score_a: 0, score_b: 0 }} }});
  assert(portal.isEventSeen("stale-http-fail", "m-1"), "Retried stale event must be marked seen once hydration succeeds");
  await sockets[0].triggerMessage({{ event_id: "stale-ok", event_type: "score_update", match_id: "m-1", tournament_id: "t-1", timestamp: oldTs, data: {{ score_a: 0, score_b: 0 }} }});
  assert(portal.isEventSeen("stale-ok", "m-1"), "Stale event with successful hydration must be marked seen");

  // 3. Same-millisecond monotonic generation race guard (Date.now frozen to exact same ms)
  const realDateNow = Date.now;
  Date.now = () => 1796900000000;
  try {{
    portal.state.selectedMatchId = "m-2";
    let resolveSameMsFetch;
    fetchHandler = async (url) => {{
      if (url === "/api/v1/matches/m-2") {{
        return new Promise((res) => {{
          resolveSameMsFetch = () => res({{
            ok: true,
            json: async () => ({{ id: "m-2", tournament_id: "t-1", status: "pending", score_a: 0, score_b: 0, winner_id: null, vetoes: [], events: [] }}),
          }});
        }});
      }}
      return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }};
    }};
    const sameMsPromise = portal.hydrateActiveMatchDetailed("m-2");
    await new Promise((r) => setTimeout(r, 10));
    portal.applyWsMatchState({{
      event_id: "same-ms-ws-1",
      event_type: "score_update",
      match_id: "m-2",
      tournament_id: "t-1",
      data: {{ score_a: 2, score_b: 1 }},
    }});
    resolveSameMsFetch();
    const sameMsRes = await sameMsPromise;
    assert.strictEqual(sameMsRes.status, "superseded_by_ws", "Monotonic match generation must reject same-ms stale REST snapshot");
    const m2Local = portal.state.activeTournament.matches.find((m) => m.id === "m-2");
    assert.strictEqual(m2Local.score_a, 2, "Same-ms WS score_a must remain intact");
    assert.strictEqual(m2Local.status, "in_progress", "Same-ms WS status must remain intact");
  }} finally {{
    Date.now = realDateNow;
  }}

  // 4. Tournament-switch asynchronous safety: stale callbacks from t-1 cannot leak into t-2
  const oldT1Socket = sockets[0];
  const delayedT1Resolvers = [];
  fetchHandler = async (url) => {{
    if (url === "/api/v1/tournaments/t-1") {{
      return new Promise((res) => {{
        delayedT1Resolvers.push(() => res({{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }}));
      }});
    }}
    if (url === "/api/v1/tournaments/t-2") {{
      return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t2Base)) }};
    }}
    if (url === "/api/v1/matches/m-f1") {{
      return {{ ok: true, json: async () => ({{ id: "m-f1", tournament_id: "t-2", status: "live", score_a: 0, score_b: 0, winner_id: null, vetoes: [], events: [] }}) }};
    }}
    return {{ ok: true, json: async () => ({{}}) }};
  }};
  const delayedT1Select = portal.selectTournament("t-1", false, false);
  const delayedT1Msg = oldT1Socket.triggerMessage({{
    event_id: "t1-late-leak-ev",
    event_type: "score_update",
    match_id: "m-1",
    tournament_id: "t-1",
    timestamp: new Date().toISOString(),
    data: {{ score_a: 9, score_b: 9 }},
  }});
  await portal.selectTournament("t-2", true);
  portal.recordSeenEvent("t2-legit-ev", "m-f1", "t-2");
  while (delayedT1Resolvers.length > 0) {{
    delayedT1Resolvers.shift()();
  }}
  await Promise.all([delayedT1Select, delayedT1Msg]);

  assert.strictEqual(portal.state.activeTournament.id, "t-2", "Delayed t-1 selectTournament must not overwrite active t-2");
  assert.strictEqual(portal.state.seenScopeTournamentId, "t-2", "Delayed t-1 callback must not alter seenScopeTournamentId");
  assert(!portal.isEventSeen("t1-late-leak-ev"), "Delayed t-1 callback must not record event IDs into t-2 scope");
  assert(portal.isEventSeen("t2-legit-ev", "m-f1"), "t-2 deduplication IDs must not be cleared by delayed t-1 callback");
  assert(!portal.isEventSeen("m1-old-ev", "m-1"), "Cross-tournament switch must not leak t-1 IDs");

  // 5. Background WS refresh of t-2 must NOT cancel an in-flight explicit switch back to t-1
  let resolveUserSwitchToT1;
  fetchHandler = async (url) => {{
    if (url === "/api/v1/tournaments/t-1") {{
      return new Promise((res) => {{
        resolveUserSwitchToT1 = () => res({{ ok: true, json: async () => JSON.parse(JSON.stringify(t1Base)) }});
      }});
    }}
    if (url === "/api/v1/tournaments/t-2") {{
      return {{ ok: true, json: async () => JSON.parse(JSON.stringify(t2Base)) }};
    }}
    if (url === "/api/v1/matches/m-1") {{
      return {{ ok: true, json: async () => JSON.parse(JSON.stringify(m1Rest)) }};
    }}
    return {{ ok: true, json: async () => ({{}}) }};
  }};
  const userSwitchPromise = portal.selectTournament("t-1", true);
  const bgRefreshDuringSwitch = await portal.selectTournament("t-2", false, false);
  assert.strictEqual(bgRefreshDuringSwitch, false, "Background refresh during pending user switch must yield immediately");
  resolveUserSwitchToT1();
  const userSwitchOk = await userSwitchPromise;
  assert.strictEqual(userSwitchOk, true, "User switch to t-1 must succeed uninterrupted");
  assert.strictEqual(portal.state.activeTournament.id, "t-1", "Active tournament must switch cleanly to t-1");

  portal.closeActiveWebSocket();
  console.log("PORTAL_JS_HARDENING_OK");
}})().catch((err) => {{
  console.error(err);
  process.exit(1);
}});
"""

    proc = subprocess.run(
        [node_bin, "-e", js_harness],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
    assert proc.returncode == 0, f"Node hardening harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert "PORTAL_JS_HARDENING_OK" in proc.stdout
