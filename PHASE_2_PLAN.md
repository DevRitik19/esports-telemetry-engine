# Phase 2 — Live Match Centre: Architecture Audit & Implementation Plan

**Branch:** `feature/live-match-centre`  
**Audit Date:** 2026-12-09  
**First Release Scope:** **Head-to-Head (`CODM` & `FIFA / EA FC`) Only — Zero Database Migrations** *(Full 5-game parity including `BGMI`, `Free Fire`, and `Smash Karts` is deferred to Phase 2E with an additive migration.)*

---

## 1. Current Architecture Findings (Verified Codebase Symbols)

### 1.1 Database Models (`app/models/`)
- **`app/models/tournament.py`**
  - `Tournament`: `id` (`UUID`), `title` (`String(200)`), `game` (`String(64)`), `game_title` (`String(64)`), `format` (`String(32)`), `format_type` (`String(32)` — `"head_to_head"`, `"battle_royale"`, `"ffa_lobby"`), `veto_enabled` (`Boolean`), `status` (`String(32)`, default `"registration"`), `map_pool` (`JSON/JSONB`), `rules_config` (`JSON/JSONB`), `registration_closes_at` (`DateTime(timezone=True)`), `starts_at` (`DateTime(timezone=True)`), `created_at`. Relationships (`cascade="all, delete-orphan"`): `teams`, `matches`, `lobbies`.
  - `Team`: `id`, `tournament_id`, `name`, `tag` (`String(5)`), `seed` (`Integer`, unique per tournament via `uq_teams_tournament_seed`), `created_at`.
- **`app/models/match.py`**
  - `Match`: Single-elimination node (`id`, `tournament_id`, `round_number`, `match_number`, `best_of` default `3`, `status` `String(32)` default `"pending"`, `team_a_id`, `team_b_id`, `winner_id`, `score_a`, `score_b`, `next_match_id`, `created_at`, `completed_at`). Relationships: `tournament`, `team_a`, `team_b`, `winner`, `next_match`, `vetoes`, `events`.
  - `MapVeto`: `id`, `match_id`, `step_order`, `team_id` (`nullable=True` for step 7 `decider`), `action` (`String(16)`), `map_name` (`String(100)`), `created_at`. Constraints: `uq_map_vetoes_match_step`, `uq_map_vetoes_match_map`.
  - `MatchEvent`: Append-only H2H telemetry log (`id`, `match_id` `UUID NOT NULL` FK -> `matches.id` `ON DELETE CASCADE`, `game_number` default `1`, `event_type` `String(64)`, `payload` `JSON/JSONB`, `created_at`). **Cannot store `Lobby` events without schema changes because `match_id` is `NOT NULL` referencing `matches.id`.**
- **`app/models/lobby.py`**
  - `Lobby`: BR / FFA lobby (`id`, `tournament_id`, `lobby_number`, `name`, `map_name`, `status` `String(32)` default `"pending"`, `created_at`, `completed_at`). Relationship `results` -> `LobbyStanding` (`cascade="all, delete-orphan"`).
  - `LobbyStanding`: Per-lobby result row (`id`, `lobby_id`, `tournament_id`, `team_id`, `placement`, `kills`, `placement_points`, `kill_points`, `wins`, `total_points`, `created_at`). Constraints: `uq_lobby_standings_lobby_team`, `uq_lobby_standings_lobby_placement`.

### 1.2 Existing API Routes & Schemas
- **`app/main.py` (`create_app`, `lifespan`):** Mounts `/static` via `StaticFiles`, serves `app/static/index.html` at `GET /` and `GET /demo`, exposes `GET /health` checking PostgreSQL (`SELECT 1`) and Redis (`ping()` with `"fallback"` state), and enables `CORSMiddleware` from `settings.CORS_ORIGINS`.
- **`app/api/v1/tournaments.py`:**
  - Public: `GET /api/v1/tournaments` (`list_tournaments`), `GET /api/v1/tournaments/{tournament_id}` (`get_tournament` -> `TournamentDetailRead`), `GET /api/v1/tournaments/{tournament_id}/standings` (`list_tournament_standings`).
  - Admin-only (`Depends(require_admin_key)`): `POST /api/v1/tournaments`, `POST /api/v1/tournaments/{id}/teams`, `POST /api/v1/tournaments/{id}/generate-bracket`, `PATCH /api/v1/tournaments/{id}/schedule`, `DELETE /api/v1/tournaments/{id}`.
  - **Notable gap in `get_tournament` (`app/api/v1/tournaments.py:135-139` & `MatchRead` in `app/schemas/tournament.py:271-290`):** `selectinload(Tournament.matches).selectinload(Match.vetoes)` is loaded, while **`Match.events` is neither eager-loaded nor included on `MatchRead`**. There is also **no `GET /api/v1/matches/{match_id}`** endpoint.
- **`app/api/v1/matches.py` (all routes protected by router-level `Depends(require_admin_key)`):**
  - `POST /api/v1/matches/{match_id}/veto` (`submit_match_veto`)
  - `POST /api/v1/matches/{match_id}/events` (`create_match_event` -> updates `Match.score_a`/`score_b`, flips `"pending"` -> `"in_progress"`, rejects `"completed"`, writes `MatchEvent`, publishes `score_update`)
  - `POST /api/v1/matches/{match_id}/complete` (`finalize_match` -> delegates to `complete_match`, publishes `match_completed`, queues Discord notification)
- **`app/api/v1/lobbies.py`:**
  - Public: `GET /api/v1/tournaments/{tournament_id}/lobbies` (`list_tournament_lobbies`)
  - Admin-only: `POST /api/v1/tournaments/{tournament_id}/lobbies` (`create_tournament_lobby`), `POST /api/v1/lobbies/{lobby_id}/results` (`submit_lobby_results`). **No `GET /api/v1/lobbies/{lobby_id}`** endpoint.
- **`app/api/v1/demo.py`:** Admin-only `POST /api/v1/admin/verify` and `POST /api/v1/demo/seed`.

### 1.3 Real-Time WebSockets & Redis Pub/Sub
- **`app/api/v1/ws.py`:** Exposes `WS /ws/matches/{match_id}` (`match_telemetry_ws`) and `WS /ws/tournaments/{tournament_id}` (`tournament_telemetry_ws`), delegating to `_handle_room_ws`.
- **`app/core/ws_manager.py` (`ConnectionManager`):** Async room registry (`_rooms`) protected by `asyncio.Lock`, automatic dead-socket pruning during `broadcast()`, and `active_connection_count()`.
- **`app/core/redis.py` (`RedisPubSubManager`):** Subscribes via `psubscribe("match:*", "tournament:*")`. If Redis is unavailable on boot or publish fails, `self.redis_available` switches cleanly to `False` and broadcasts locally via `ws_manager.broadcast()`.
- **`app/schemas/events.py` (`TelemetryEvent`):** Envelope (`event_type`, `match_id`, `tournament_id`, `lobby_id`, `timestamp`, `data`) supporting `"veto_update"`, `"score_update"`, `"match_completed"`, `"standings_update"`, `"bracket_update"`, `"schedule_update"`, `"tournament_deleted"`. **Currently has no top-level `event_id` field.**

### 1.4 Services, Auth, Frontend & Tests
- **`app/core/presets.py` (`GAME_PRESETS`):** `codm` (`head_to_head`, `veto_enabled=True`), `fifa` (`head_to_head`, `veto_enabled=False`), `bgmi` (`battle_royale`), `free_fire` (`battle_royale`), `smash_karts` (`ffa_lobby`).
- **`app/services/bracket_engine.py`:** `compute_seeded_pairings`, `generate_single_elim_bracket`, `complete_match` (atomic transaction setting `winner_id`, `completed_at`, advancing to `next_match.team_a_id` or `team_b_id`, marking tournament `"completed"` on Finals; raises `409 Conflict` if `match.status == "completed"`).
- **`app/services/veto_engine.py`:** `BO1_SEQUENCE`, `BO3_SEQUENCE`, `BO5_SEQUENCE`, `submit_veto_action`.
- **`app/services/lobby_engine.py`:** `calculate_lobby_points`, `build_lobby_read`, `compute_cumulative_standings`, `create_lobby`, `record_lobby_results` (replaces existing `LobbyStanding` rows via `delete(LobbyStanding)` without persisting an audit log).
- **`app/api/deps.py` (`require_admin_key`):** Constant-time `secrets.compare_digest` check against `settings.ADMIN_API_KEY`. All `GET` and `WS` routes are public.
- **`app/static/` (`index.html`, `css/portal.css`, `js/portal.js`):** Modular HTML + custom CSS (`portal.css`, replacing Tailwind CDN while preserving utility grid helpers) + Vanilla JS (`portal.js`). Uses `connectTournamentWs()`, `matchEventsByMatchId` (in-memory only), `renderBroadcast()`, `renderH2HStage()`, `renderLobbyStage()`, `renderPocStudio()`, and `adminFetch()`.
- **`tests/` (`conftest.py`, `test_bracket_engine.py`, `test_veto_engine.py`, `test_ws_telemetry.py`, `test_multi_game_engines.py`):** 17 passing integration and unit tests on in-memory SQLite (`aiosqlite`) + `FakeRedis`.

---

## 2. Reusable Existing Building Blocks

| Layer | Existing Asset | How Phase 2 Reuses It |
| :--- | :--- | :--- |
| **Database** | `Match`, `MapVeto`, `MatchEvent` | `MatchEvent` (`JSON/JSONB payload`) stores persistent H2H timeline entries (`score_update`, `status_change`, `result_correction`) and `Match.status` (`String(32)`) supports canonical lifecycle strings with **zero DB migration** for Phase 2A–2D. |
| **WebSockets** | `WS /ws/matches/{match_id}`, `WS /ws/tournaments/{tournament_id}`, `ConnectionManager`, `RedisPubSubManager` | Dedicated H2H Match Centre subscribes cleanly to `/ws/matches/{match_id}` alongside existing `/ws/tournaments/{tournament_id}` hub views without modifying broker architecture. |
| **Auth** | `require_admin_key`, `POST /api/v1/admin/verify`, `adminFetch()` | All new lifecycle and result-correction endpoints reuse `Depends(require_admin_key)` and existing POC unlock state. |
| **Services** | `complete_match`, `submit_veto_action` | Core bracket advancement and BO1/BO3/BO5 veto validation remain untouched; Phase 2 wraps lifecycle guards and safe correction around them. |
| **Frontend** | `portal.js` (`renderBroadcast`, `getTeamCrestSvg`, `recordLiveMatchEvent`, `formatTickerFromEvent`, `renderMatchVetoControls`) | Extends `#broadcast` / deep-linkable Live Match Centre without breaking existing `#standings`, `#tournaments`, or `#poc-studio` flows. |

---

## 3. Feature Gap Analysis (First Release: CODM & FIFA; Parity Extension: BR / FFA)

| Proposed Capability | Status | Current Support & Exact Gap |
| :--- | :--- | :--- |
| **Match overview** (tournament, game, teams, format, status, round, map, scheduled time) | **Partially Supported** | Tournament, game, teams, format, status, round exist on `TournamentDetailRead` + `MatchRead`. **Missing:** direct `GET /api/v1/matches/{match_id}` endpoint returning enriched match overview; derived `active_map` from `MapVeto`/`MatchEvent`; per-match `scheduled_at` (MVP uses `Tournament.starts_at`). |
| **Live scoreboard with game-specific scoring** | **Partially Supported** | `CODM`/`FIFA` series score (`score_a`, `score_b`) + `MatchEvent.payload` (`mode`, `map`, `score_a`, `score_b`) exist. **Missing:** persisted map/round scores on reload because `MatchRead` omits `events`. *(BR/FFA mid-lobby live scoring deferred to Phase 2E.)* |
| **Match timeline** (score changes, round updates, map changes, referee actions) | **Partially Supported (H2H)** / **Missing (Lobby)** | `MatchEvent` persists H2H events, **but is never returned by any GET endpoint**. **Important:** BR/FFA lobby audit history **is NOT possible** using `MatchEvent` without schema changes because `match_events.match_id` is `NOT NULL` referencing `matches.id` — deferred to Phase 2E. |
| **Canonical match status** (`pending`/`scheduled` -> `live` <-> `paused` -> `completed` / `cancelled`) | **Partially Supported** | `Match.status` is `String(32)` using `"pending"`, `"in_progress"`, `"completed"`. **Missing:** `"scheduled"`, `"live"`, `"paused"`, `"cancelled"` transition validation, write blocking on `"paused"`/`"cancelled"`, and referee lifecycle endpoint. |
| **Live connection indicator & reconnect handling** | **Already Supported (Needs Resilience Upgrade)** | `#ws-status-badge` and 2.5s reconnect exist in `portal.js`. **Missing:** exponential backoff + jitter, REST hydration on `onopen` after disconnect, `WS /ws/matches/{id}` wiring, and top-level `event_id` deduplication across room switches. |
| **Referee controls** (`start`, `pause`, `resume`, `cancel`, `complete`) | **Partially Supported** | Only `complete` exists (`POST /api/v1/matches/{id}/complete`). **Missing:** `PATCH /api/v1/matches/{id}/status` and POC Match Centre UI buttons. |
| **Referee result correction with audit trail** | **Missing (H2H)** | `complete_match()` raises `409 Conflict` once `"completed"`. **Missing:** `PATCH /api/v1/matches/{id}/result` with winner/score validation, atomic transaction, downstream bracket integrity checks, and persisted `before`/`after` snapshot `MatchEvent`. *(Lobby correction audit deferred to Phase 2E.)* |
| **Spectator read-only view** | **Already Supported** | `GET` and `WS` routes are public; POC Studio hidden behind `X-Admin-Key`. Extend cleanly into Live Match Centre UI. |
| **Match history & final result summary** | **Partially Supported** | Bracket cards show final winner and scoreline; **missing** consolidated Match Centre summary with veto strip, persistent round timeline, and referee correction history. |
| **Responsive mobile layout** | **Already Supported (Extend for Match Centre)** | Phase 1.5 verified `390px`, `768px`, `1366px`, `1440px` layouts cleanly. New Match Centre panels must adhere to `portal.css` breakpoints. |

---

## 4. Canonical Match Lifecycle & Ordering Rules

### 4.1 Canonical Status State Machine (`CODM` & `FIFA` H2H)
- **Canonical states:** `scheduled`, `live`, `paused`, `completed`, `cancelled`.
- **Backward-compatible database aliases:**
  - Existing `pending` values map logically to `scheduled` (accept both `"pending"` and `"scheduled"` as initial pre-match state).
  - Existing `in_progress` values map logically to `live` (created automatically by legacy `POST /events` if still in `pending`/`scheduled`).
- **Allowed state transitions:**
  - `pending` / `scheduled` -> `live`, `cancelled`
  - `in_progress` / `live` -> `paused`, `completed` *(via `/complete`)*, `cancelled`
  - `paused` -> `live`, `cancelled`
  - `completed` & `cancelled` -> **Terminal states** for normal status transitions (`PATCH /status` must reject transitions out of `completed` or `cancelled` with `409 Conflict`). Only the dedicated result-correction workflow (`PATCH /api/v1/matches/{id}/result`) may revise a `completed` match's scores/winner.
- **Lifecycle Enforcement Guards on Existing H2H Endpoints:**
  - `POST /api/v1/matches/{id}/events`: **Reject `"paused"`, `"cancelled"`, and `"completed"` with HTTP `409 Conflict`** (or preserve `"completed"` behavior while blocking `"paused"`/`"cancelled"` cleanly).
  - `POST /api/v1/matches/{id}/veto`: **Reject `"cancelled"` (and `"completed"`)**; allow veto during `"pending"`/`"scheduled"`/`"live"`/`"in_progress"` unless tournament rules require pre-live veto.
  - `POST /api/v1/matches/{id}/complete`: **Reject `"paused"` and `"cancelled"`** (`409 Conflict`); require match to be `"pending"`/`"scheduled"`/`"live"`/`"in_progress"` with both `team_a_id` and `team_b_id` assigned.

### 4.2 Strict Event Persistence & Broadcast Ordering
Every mutating match endpoint (`PATCH /status`, `POST /events`, `POST /veto`, `POST /complete`, `PATCH /result`) **must** follow this deterministic pipeline:
1. **Validate:** Authenticate (`require_admin_key`), validate Pydantic input, acquire row locks (`SELECT ... FOR UPDATE`), and verify lifecycle/bracket preconditions.
2. **Persist in One Transaction:** Write both the state mutation (`Match` / downstream `next_match`) and the audit `MatchEvent` (`id` pre-assigned as `UUID`) inside the same SQLAlchemy `AsyncSession` transaction.
3. **Commit:** `await session.commit()` completes durably before any network fan-out occurs. (Failed validations or DB errors roll back with zero phantom WebSocket events.)
4. **Broadcast Committed Event:** Publish the `TelemetryEvent` (carrying `event_id = match_event.id` or newly generated `UUID`) via `RedisPubSubManager` to `match:{match_id}` and `tournament:{tournament_id}`.
- **Failure Recovery (REST Hydration):** If Redis/WebSocket delivery fails after commit or a client temporarily drops connectivity, the client recovers authoritative state via **REST hydration** (`GET /api/v1/matches/{match_id}` and `GET /api/v1/tournaments/{tournament_id}`) on WebSocket `onopen` reconnect.
- **Future Enhancement (Not MVP):** A database-backed **transactional outbox** table/relay can be layered later if multi-broker guaranteed at-least-once delivery is ever required; it is **not** needed for Phase 2 MVP.

---

## 5. Phased Delivery Plan (Dependency Order)

> **First Release Scope Statement:** Phases **2A, 2B, 2C, and 2D** deliver the complete Live Match Centre for **Head-to-Head games (`CODM` and `FIFA / EA FC`) only**, with **zero database migrations** and **100% backward compatibility** across existing endpoints and tests. **Phase 2E** extends parity to Battle Royale / Solo FFA games (`BGMI`, `Free Fire`, `Smash Karts`) via a dedicated additive Alembic migration.

1. **Phase 2A — H2H Read APIs & Persistent Match History (Zero DB Migration):**
   - Add `GET /api/v1/matches/{match_id}` returning full match overview, teams, tournament metadata, `vetoes`, and persisted ordered `events` (`MatchEvent` history).
   - Keep `GET /api/v1/tournaments/{id}` (`MatchRead`) backward compatible (or expose optional `events` only if non-breaking; keeping `GET /matches/{id}` dedicated avoids bloating full bracket payloads).
2. **Phase 2B — H2H Lifecycle State Machine & Safe Result Corrections (Zero DB Migration):**
   - Implement `PATCH /api/v1/matches/{match_id}/status` enforcing canonical transitions (`pending`/`scheduled` -> `live` <-> `paused` -> `completed` / `cancelled`) and persisting `"status_change"` `MatchEvent` records.
   - Enforce `"paused"` and `"cancelled"` guards in `matches.py` (`/events`), `veto_engine.py`, and `bracket_engine.py`.
   - Implement `PATCH /api/v1/matches/{match_id}/result` inside an atomic transaction: validate `winner_id` membership + score consistency (`score_a`, `score_b`), persist `"result_correction"` `MatchEvent` (`before`, `after`, `reason`, `actor_label`, `corrected_at`), and enforce strict downstream bracket checks (`409 Conflict` if `winner_id` changes when `next_match` is no longer `pending`/`scheduled`, already has a winner, or its slot no longer holds the previous winner).
3. **Phase 2C — WebSocket Resilience & `event_id` Deduplication (Zero DB Migration):**
   - Add `event_id: UUID` to `TelemetryEvent` (`app/schemas/events.py`) and ensure every broadcast sets a deterministic/unique `event_id`.
   - Upgrade `portal.js` to support exponential backoff + jitter reconnection, `onopen` REST hydration, single-active-room switching (closing previous room before subscribing to `WS /ws/matches/{match_id}` or `WS /ws/tournaments/{tournament_id}`), and `seenEventIds` deduplication.
4. **Phase 2D — H2H Live Match Centre UI (`CODM` & `FIFA`):**
   - Upgrade `#broadcast` and add match-focused Match Centre view in `index.html`, `portal.css`, `portal.js`: match overview bar (status pill, round, best-of, scheduled window from tournament `starts_at`, current map from vetoes/events), game-specific live scoreboard (`CODM` map/mode/veto breakdown, `FIFA` pitch scoreline), persistent chronological timeline (including referee status & correction logs), `ONLINE` / `RECONNECTING` / `OFFLINE` indicator, read-only spectator lock, POC-only `Start` / `Pause` / `Resume` / `Cancel` & `Correct Result` controls, and responsive `390px`/`768px`/`1440px` layouts.
5. **Phase 2E — Full 5-Game Parity (`BGMI`, `Free Fire`, `Smash Karts`) + Additive Migration *(Deferred Extension)*:**
   - Add Alembic migration (`003`) creating `lobby_events` (`id`, `lobby_id` FK, `event_type`, `payload`, `created_at`) and nullable `scheduled_at` / `started_at` on `matches` and `lobbies`.
   - Add `GET /api/v1/lobbies/{lobby_id}`, `PATCH /api/v1/lobbies/{lobby_id}/status`, audit snapshots on `POST /lobbies/{lobby_id}/results` edits, `"lobby_event"` WS broadcasts, and Match Centre views for `BGMI`, `Free Fire`, and `Smash Karts`.

---

## 6. Proposed API Contracts & WebSocket Payloads *(PROPOSALS — Not Existing Contracts)*

> **Note:** All contracts below are **proposals** for Phase 2 and are not yet implemented. Existing v1 endpoints remain unchanged for backward compatibility.

### 6.1 Proposed H2H Public Read Endpoint (Phase 2A)
- **`GET /api/v1/matches/{match_id}`** *(Proposal)* -> `200 OK`
  ```json
  {
    "id": "uuid",
    "tournament_id": "uuid",
    "tournament_title": "CODM Collegiate Championship",
    "game_title": "codm",
    "format_type": "head_to_head",
    "veto_enabled": true,
    "round_number": 1,
    "match_number": 1,
    "best_of": 3,
    "status": "live",
    "scheduled_at": "2026-12-09T14:30:00Z",
    "created_at": "2026-12-09T14:00:00Z",
    "completed_at": null,
    "score_a": 1,
    "score_b": 0,
    "team_a": { "id": "uuid", "name": "Apex", "tag": "APEX", "seed": 1 },
    "team_b": { "id": "uuid", "name": "Eclipse", "tag": "ECLP", "seed": 8 },
    "winner_id": null,
    "vetoes": [],
    "events": [
      {
        "id": "uuid",
        "match_id": "uuid",
        "game_number": 1,
        "event_type": "score_update",
        "payload": { "mode": "Hardpoint", "map": "Hacienda", "score_a": 250, "score_b": 190 },
        "created_at": "2026-12-09T14:42:00Z"
      }
    ]
  }
  ```
  *(Note: In Phase 2A–2D without migration, `scheduled_at` derives from `tournament.starts_at`.)*

### 6.2 Proposed H2H Referee Endpoints (`Depends(require_admin_key)`) (Phase 2B)
- **`PATCH /api/v1/matches/{match_id}/status`** *(Proposal)* -> `200 OK`
  - Request:
    ```json
    {
      "status": "paused",
      "reason": "Player disconnect technical pause",
      "actor_label": "Head Referee"
    }
    ```
  - Validations: Transition must follow Section 4.1; `reason` optional for `live`, recommended/max 280 chars for `paused`/`cancelled`. Atomically updates `Match.status`, persists `"status_change"` `MatchEvent`, commits, and broadcasts `"match_status_updated"`.
- **`PATCH /api/v1/matches/{match_id}/result`** *(Proposal — Atomic Result Correction with Audit Trail)* -> `200 OK`
  - Request:
    ```json
    {
      "winner_id": "uuid-team-a",
      "score_a": 2,
      "score_b": 1,
      "reason": "Corrected Map 2 final round scoreline",
      "actor_label": "Tournament POC"
    }
    ```
  - Mandatory Safety & Consistency Checks:
    1. Match must be in `"completed"` state (use `/complete` for initial finalization; reject `"cancelled"` or incomplete matches with `409`/`400`).
    2. `winner_id` must equal `match.team_a_id` or `match.team_b_id`.
    3. `score_a >= 0`, `score_b >= 0`, and score consistency must hold: if `winner_id == team_a_id`, require `score_a >= score_b` (and if `score_a != score_b`, winner must hold the higher score; reject contradictory winner/score pairs with `400 Bad Request`).
    4. If `winner_id != previous_winner_id` and `match.next_match_id` is not `None`:
       - Lock downstream `next_match` (`SELECT ... FOR UPDATE`).
       - Verify `next_match.status in {"pending", "scheduled"}`.
       - Verify `next_match.winner_id is None`.
       - Check the target slot (`team_a_id` if `match.match_number % 2 == 1` else `team_b_id`): verify it **still equals `previous_winner_id`**.
       - If any of these downstream checks fail -> **reject with `409 Conflict`** (never silently alter completed or active downstream matches).
       - Otherwise atomically update that downstream slot to the new `winner_id`.
    5. Persist a `"result_correction"` `MatchEvent` containing `before` (`winner_id`, `score_a`, `score_b`, `status`), `after` (`winner_id`, `score_a`, `score_b`, `status`), `reason` (non-empty string), `actor_label`, and server UTC `corrected_at` timestamp, commit, and broadcast `"result_corrected"`.

### 6.3 Proposed WebSocket Payload Updates (`TelemetryEvent`) (Phase 2C)
- **Schema proposal (`app/schemas/events.py`):**
  - Add top-level **`event_id: UUID = Field(default_factory=uuid4)`** to `TelemetryEvent` (for persisted `MatchEvent` operations, set `event_id = match_event.id` so WS frames match REST history IDs 1:1).
  - Extend `event_type` literal with `"match_status_updated"` and `"result_corrected"` (plus `"lobby_event"` in Phase 2E):
  ```json
  {
    "event_id": "550e8400-e29b-41d4-a716-446655440123",
    "event_type": "match_status_updated",
    "match_id": "uuid",
    "tournament_id": "uuid",
    "timestamp": "2026-12-09T14:45:00Z",
    "data": {
      "from_status": "live",
      "to_status": "paused",
      "reason": "Player disconnect technical pause",
      "actor_label": "Head Referee"
    }
  }
  ```
  ```json
  {
    "event_id": "550e8400-e29b-41d4-a716-446655440456",
    "event_type": "result_corrected",
    "match_id": "uuid",
    "tournament_id": "uuid",
    "timestamp": "2026-12-09T15:05:00Z",
    "data": {
      "before": { "winner_id": "uuid-a", "score_a": 2, "score_b": 0, "status": "completed" },
      "after": { "winner_id": "uuid-a", "score_a": 2, "score_b": 1, "status": "completed" },
      "reason": "Corrected Map 2 final round scoreline",
      "actor_label": "Tournament POC",
      "corrected_at": "2026-12-09T15:05:00Z"
    }
  }
  ```
- **Frontend Deduplication (`portal.js`):**
  - Track `state.seenEventIds` (a capped Set of up to 250 recent `payload.event_id` values). Any duplicate WS delivery (e.g., overlapping reconnect or brief subscription handoff between `WS /ws/tournaments/{id}` and `WS /ws/matches/{id}`) with an already-seen `event_id` is ignored idempotently.
  - Ensure only **one** active WebSocket connection exists at a time by always closing the prior `state.ws` cleanly with `state.wsClosingIntentionally = true` before connecting to a match or tournament room.

---

## 7. Database Changes & Migration Decision

- **First Release (Phases 2A–2D — `CODM` & `FIFA` Live Match Centre): ZERO Database Migrations Required.**
  - `Match.status` is `String(32)` (no SQL `ENUM` constraint), supporting `"scheduled"`, `"live"`, `"paused"`, `"completed"`, `"cancelled"`, plus legacy `"pending"` and `"in_progress"`.
  - `MatchEvent` (`id`, `match_id`, `game_number`, `event_type`, `payload` `JSON/JSONB`, `created_at`) already persists H2H status changes, score events, and `before`/`after` result-correction audit logs.
- **Future Parity Extension (Phase 2E — `BGMI`, `Free Fire`, `Smash Karts`): One Additive Alembic Migration Required (`003` after `2deea4431538`).**
  - **Why:** `MatchEvent.match_id` is `NOT NULL` referencing `matches.id`, so BR/FFA lobby timelines and lobby score-edit audit history **cannot** be stored in `match_events` without altering the schema.
  - **Additive Changes in Phase 2E:** Add `lobby_events` (`id`, `lobby_id` FK -> `lobbies.id` `ON DELETE CASCADE`, `event_type`, `payload` `JSON/JSONB`, `created_at`) and nullable `scheduled_at` / `started_at` columns on `matches` and `lobbies`. Fully reversible via `alembic downgrade 2deea4431538`.

---

## 8. Security & Authorization Considerations

1. **Admin Protection:** `PATCH /api/v1/matches/{id}/status` and `PATCH /api/v1/matches/{id}/result` **must** depend on `require_admin_key` (`X-Admin-Key` verified via `secrets.compare_digest`). Public `GET /api/v1/matches/{id}` and `WS` routes stay strictly read-only.
2. **Audit Accountability Under Single Admin Key:** Because one `ADMIN_API_KEY` is shared across club organizers, capture `actor_label` (max 80 chars, sanitized/escaped on render) + mandatory `reason` (max 280 chars) alongside server UTC timestamps on corrections.
3. **XSS & Payload Hygiene:** Validate numeric bounds (`score >= 0`, `game_number >= 1`) and string lengths via Pydantic v2; render all timeline reasons/actors/map names through `escapeHtml()` in `portal.js`.

---

## 9. Test Plan

1. **Backend Unit & Integration Tests (`tests/`):**
   - `GET /api/v1/matches/{id}`: verifies teams, vetoes, persisted ordered `events`, and `404` for unknown ID.
   - Lifecycle transitions (`PATCH /status`): tests `pending/scheduled -> live -> paused -> live -> completed`, `cancelled` from non-terminal states, rejection (`409`) of invalid transitions out of terminal `completed`/`cancelled`, rejection (`409`) of `POST /events` & `POST /complete` on `paused`/`cancelled`, and compatibility with existing `pending` & `in_progress` matches.
   - Result correction (`PATCH /result`): tests valid score correction + `MatchEvent` snapshot (`before`, `after`, `reason`, `actor_label`, `corrected_at`), contradictory winner/score rejection (`400`), valid winner swap updating `pending` downstream `next_match` slot, and `409 Conflict` when `next_match` is `live`/`completed`, already has a winner, or holds a different team.
   - Auth checks: `401 Unauthorized` without `X-Admin-Key` on both new `PATCH` endpoints.
2. **WebSocket & Resilience Tests (`tests/test_ws_telemetry.py`):**
   - Verify committed `match_status_updated` and `result_corrected` events carry unique `event_id` values and broadcast to both `WS /ws/matches/{id}` and `WS /ws/tournaments/{id}` under FakeRedis and in-memory fallback.
   - Verify failed DB validation/rollback produces **zero** WebSocket broadcasts.
3. **Frontend & Regression Suite:**
   - Verify `100%` DOM ID binding and all 17 existing tests (`test_bracket_engine.py`, `test_veto_engine.py`, `test_ws_telemetry.py`, `test_multi_game_engines.py`) plus `uv run ruff check .` remain green.
   - Browser QA across `1440px`, `768px`, and `390px`: spectator read-only check, reload timeline persistence check, live WS reconnect + `event_id` deduplication across match/tournament switches, and POC lifecycle/correction flows.

---

## 10. Risks, Backward Compatibility & Rollback Strategy

- **Backward Compatibility Guarantees:**
  - Existing endpoints (`POST /tournaments`, `/teams`, `/generate-bracket`, `/veto`, `/events`, `/complete`, `/lobbies`, `/results`, `/schedule`, `DELETE`, `POST /demo/seed`, `WS /ws/matches/{id}`, `WS /ws/tournaments/{id}`) retain exact URL paths, status codes, and response models.
  - Legacy statuses `"pending"` and `"in_progress"` remain valid everywhere so existing seeded records and all 17 tests pass unchanged.
  - Existing frontend views (`#home`, `#tournaments`, `#standings`, `#fixtures`, `#highlights`, `#poc-studio`) stay operational.
- **Key Risks & Mitigations:**
  - *Duplicate events during room switch:* Eliminated by top-level `event_id` + frontend `seenEventIds` Set + single active WS connection discipline.
  - *Bracket corruption via post-hoc winner edits:* Eliminated by row-level locking (`SELECT ... FOR UPDATE`) and strict downstream `next_match` `409` guards.
- **Rollback Strategy:** Since Phases 2A–2D introduce **no database migrations** and only additive routes/schema fields/UI panels, rollback is a clean code revert with zero database downtime or data loss.

---

## 11. Phase Acceptance Criteria

- **Phase 2A (H2H Read APIs & History):** `GET /api/v1/matches/{id}` returns teams, vetoes, and persisted `MatchEvent` timeline; reloading a browser restores full match history without loss.
- **Phase 2B (H2H Lifecycle & Corrections):** Referees can start, pause, resume, cancel, and safely correct completed `CODM` / `FIFA` results atomically with `before`/`after` audit logs; paused/cancelled writes return `409`; unsafe downstream corrections return `409`; unauthenticated calls return `401`.
- **Phase 2C (WebSocket Resilience):** All `TelemetryEvent` frames carry `event_id`; client reconnects with backoff, hydrates via REST on reconnect, and deduplicates across match/tournament switches with zero duplicate UI updates.
- **Phase 2D (H2H Live Match Centre UI):** Spectators have a responsive (`390px`–`1440px`), read-only `CODM` & `FIFA` Match Centre displaying overview, scoreboard, map vetoes, chronological timeline, and final/audit summary; POCs can drive lifecycle & corrections cleanly.
- **Phase 2E (Deferred 5-Game Parity):** `BGMI`, `Free Fire`, and `Smash Karts` Match Centre parity, `lobby_events` audit table, and per-match/lobby `scheduled_at`/`started_at` columns delivered via additive Alembic migration `003`.

---

## 12. Implementation Readiness

- **Ready to Start Immediately:** **Phase 2A** (H2H `GET /api/v1/matches/{match_id}` & persistent timeline exposure), followed immediately by **Phase 2B** (`PATCH /status` and `PATCH /result`) on branch `feature/live-match-centre`.
- **Settled Architectural Decisions:**
  1. **First release scope is `CODM` and `FIFA / EA FC` (H2H) only**; all 5-game BR/FFA Match Centre parity waits for Phase 2E.
  2. Canonical H2H lifecycle (`pending`/`scheduled` -> `live` <-> `paused` -> `completed` / `cancelled`) preserves existing `"pending"` and `"in_progress"` rows.
  3. Atomic transaction + persist-before-commit-before-broadcast ordering, backed by REST hydration recovery on reconnect (transactional outbox deferred).
  4. Unique `event_id` on `TelemetryEvent` for deterministic frontend deduplication.
  5. Safe result correction guards downstream matches strictly with `409 Conflict` rather than silently altering finished downstream rounds.
- **Deferred Features:** Phase 2E BR/FFA (`BGMI`, `Free Fire`, `Smash Karts`) lobby Match Centre, `lobby_events` audit table, per-match/lobby `scheduled_at`/`started_at` columns, transactional outbox, and multi-user referee accounts.
- **Database Migration Decision:** **Zero database migrations are required for Phases 2A–2D.** One additive, reversible Alembic migration is deferred cleanly to **Phase 2E** when BR/FFA `lobby_events` and match/lobby scheduling columns are introduced.
