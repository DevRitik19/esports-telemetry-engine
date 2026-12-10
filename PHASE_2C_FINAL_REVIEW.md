# Phase 2C — Final Review & Verification Report

**Repository:** `DevRitik19/esports-telemetry-engine`  
**Branch:** `feature/live-match-centre`  
**Scope:** Independent code-level audit, race/deduplication hardening, and regression verification for Phase 2C (WebSocket Resilience)

---

## 1. Files Inspected & Modified

### Files Inspected
- `app/static/js/portal.js` — Client state, scoped deduplication, REST hydration, WebSocket lifecycle, reconnect backoff, and UI event bindings
- `app/api/v1/matches.py` — H2H REST detail route, lifecycle status transition, result correction, veto, score event, and match completion endpoints
- `app/api/v1/tournaments.py` — Tournament creation, team registration, bracket generation, schedule updates, and cascade deletion telemetry broadcasts
- `app/services/bracket_engine.py` — `complete_match()`, `transition_match_status()`, `correct_match_result()`, `_resolve_downstream_slot()`, and `get_match_with_details()`
- `app/services/veto_engine.py` — `submit_veto_action()` atomic persistence and rollback guard
- `app/schemas/events.py` — `TelemetryEvent`, `VetoUpdateData`, `ScoreUpdateData`, `MatchCompletedData`, `MatchStatusUpdatedData`, `ResultCorrectedData`
- `app/core/ws_manager.py` & `app/api/v1/ws.py` — `ConnectionManager` room subscriptions and `/ws/matches/{match_id}` + `/ws/tournaments/{tournament_id}` endpoints
- `tests/test_phase2c_ws_resilience.py` — Backend WS broadcast/rollback tests and Node JS resilience harnesses
- `tests/test_match_lifecycle_and_corrections.py` & `tests/conftest.py` — H2H bracket slot consistency, rollback, and SQLite test fixtures

### Files Modified in This Review Pass
- `app/static/js/portal.js`
- `tests/test_phase2c_ws_resilience.py`
- `tests/test_match_lifecycle_and_corrections.py` (restored deterministic `session.flush()` ordering and downstream `fin_restore` before rollback assertion in `test_slot_consistency_non_parity_feeders_opposite_slot_untouched_and_rollback`)

*(Also created this deliverable: `PHASE_2C_FINAL_REVIEW.md`.)*

---

## 2. Bugs Discovered & Fixes Applied

1. **Background WebSocket refresh could cancel an explicit user tournament switch (`app/static/js/portal.js`):**
   - **Root cause:** `selectTournament()` previously incremented a single shared `state.tournamentSelectGen` counter on both explicit user tournament switches (`reconnectWs=true`) and background WS refreshes (`selectTournament(activeTid, false, false)`). If a user clicked Tournament B while Tournament A was active, and Tournament A's WebSocket fired a background refresh before Tournament B's HTTP fetch resolved, the background refresh bumped `tournamentSelectGen` and caused the user's in-flight switch to Tournament B to abort.
   - **Fix:** Split explicit switch tracking (`state.tournamentSwitchGen` + `state.pendingTournamentId`) from background refresh tracking (`state.tournamentSelectGen`). Background refreshes now yield immediately whenever `state.pendingTournamentId` targets a different tournament, cannot advance `tournamentSwitchGen`, and clear `pendingTournamentId` reliably in a `finally` block. Also guarded `socket.onopen` and `loadHub()` against `state.tournamentSwitchGen` changes.

2. **Socket message handler checked stale `tournamentSelectGen` across awaits (`app/static/js/portal.js`):**
   - **Root cause:** `socket.onmessage` captured `startSelectGen` before calling `selectTournament(activeTid, false, false)`, then checked `state.tournamentSelectGen === startSelectGen` / `state.tournamentSwitchGen === startSwitchGen` afterward.
   - **Fix:** `selectTournament()` now returns `true` only if committed cleanly (`false` if superseded or failed), and `socket.onmessage` tracks `startSwitchGen` + post-refresh `activeGenCheck` across all subsequent `await` boundaries (`hydrateActiveMatchDetailed()`, `refreshAllDetails()`, and `recordSeenEvent()`).

3. **Duplicate `test_slot_consistency_non_parity_feeders_opposite_slot_untouched_and_rollback` test instability (`tests/test_match_lifecycle_and_corrections.py`):**
   - **Root cause:** Re-numbering `m1.match_number = 2` and `m2.match_number = 4` in a single flush triggered SQLite `UNIQUE constraint failed` depending on ORM flush order, and swapping `finals` team slots before the `failing_commit()` rollback check raised `409 Conflict` before reaching `session.commit()` without restoring the slots first.
   - **Fix:** Added `await session.flush()` after `m2.match_number = 4` before setting `m1.match_number = 2`, and restored `restore_session` + `fin_clean`/`sf1_clean` assertions prior to the simulated `commit()` failure check.

4. **Prior Phase 2C hardening verified in place (`app/static/js/portal.js`, `app/services/veto_engine.py`, `app/api/v1/matches.py`):**
   - Two-tier bounded deduplication (`seenEventIds` capped at `300` + per-match `seenIdsByMatchId` capped at `100` IDs across `32` LRU matches + preserved `vetoes` and `50` cached events).
   - Stale-event reconciliation only marks `event_id` seen on `"hydrated"` or `"superseded_by_ws"` in the matching connection/switch scope, keeping HTTP/network failures and match switches retryable and cleaning `inFlightEventIds` in `finally`.
   - Same-millisecond monotonic per-match generation (`matchUpdateGenByMatchId`) prevents slower REST snapshots from overwriting newer WS state even when `Date.now()` returns identical timestamps.
   - `submit_veto_action()` wraps writes in `try ... except Exception: await session.rollback(); raise`, and `finalize_match()` uses deterministic `uuid5` for `match_completed`.

---

## 3. WebSocket Event Flow & Commit-Before-Broadcast Verification

All five H2H write endpoints in `app/api/v1/matches.py` adhere strictly to **Validate -> Persist -> Commit -> Broadcast**:

| Endpoint | Event Type | Stable `event_id` Source | Commit-Before-Broadcast & Rollback |
| :--- | :--- | :--- | :--- |
| `PATCH /api/v1/matches/{match_id}/status` | `match_status_updated` | Persisted `MatchEvent.id` (`event_type="status_change"`) | `transition_match_status()` validates, writes state + audit event, commits (rollback on exception), then publishes once to `match:{id}` and `tournament:{id}`. |
| `PATCH /api/v1/matches/{match_id}/result` | `result_corrected` | Persisted `MatchEvent.id` (`event_type="result_correction"`) | `correct_match_result()` validates, guards downstream bracket slot, commits atomically (rollback on exception), then publishes once to `match:{id}` and `tournament:{id}`. |
| `POST /api/v1/matches/{match_id}/veto` | `veto_update` | Persisted `MapVeto.id` per recorded step | `submit_veto_action()` commits (with rollback on exception), then publishes once per step (including auto-decider when step 6 completes). |
| `POST /api/v1/matches/{match_id}/events` | `score_update` | Persisted `MatchEvent.id` | Validates, locks row, writes `MatchEvent`, commits (rollback on exception), then publishes once to `match:{id}` and `tournament:{id}`. |
| `POST /api/v1/matches/{match_id}/complete` | `match_completed` | Deterministic `uuid5(NAMESPACE_URL, f"match_completed:{match.id}:{match.completed_at.isoformat()}")` | `complete_match()` commits atomically (rollback on exception), rejects repeated completion with `409 Conflict` prior to commit/broadcast, then publishes once. |

`GET /api/v1/matches/{match_id}` returns eager-loaded authoritative persisted match state (`MatchDetailRead`) with vetoes ordered by `step_order` and events ordered deterministically by `(created_at, game_number, str(id))`. Each mutation publishes once per channel (`match:{id}` and `tournament:{id}`) sharing the same `event_id`; clients subscribe to a single active room (`syncTelemetrySubscription`) and deduplicate across room transitions via `seenEventIds` / `seenIdsByMatchId`.

---

## 4. Deduplication Strategy & Memory-Bound Limitations

- **Tier 1 (Tournament Scope):** `state.seenEventIds` + FIFO `state.seenEventQueue` bounded to `MAX_SEEN_EVENT_IDS = 300`.
- **Tier 2 (Match Scope + Persisted Entities):**
  - `state.seenIdsByMatchId` keeps at most `MAX_PER_MATCH_SEEN_IDS = 100` IDs per match across at most `MAX_TRACKED_MATCH_CACHES = 32` LRU matches (only for matches in `isMatchInActiveScope()`).
  - `isEventSeen(eventId, matchId)` also verifies `activeMatch.vetoes` (all `MapVeto` IDs, up to 7), `state.matchEventsByMatchId` (up to `MAX_CACHED_EVENTS_PER_MATCH = 50`), and preserved `activeMatch.events`.
  - Same-tournament refreshes in `selectTournament()` preserve previously hydrated `events` arrays instead of dropping them.
- **Tournament Isolation:** `resetSeenEvents(tournamentId)` clears `seenEventIds`, `seenEventQueue`, `seenIdsByMatchId`, `inFlightEventIds`, and prior-tournament `matchEventsByMatchId` entries when switching tournaments, and `recordSeenEvent()` rejects writes targeting a non-active `seenScopeTournamentId`.
- **Documented Limitation:** Unbounded historical duplicate rejection across arbitrarily long sessions (> 300 tournament-wide IDs and > 100 per-match IDs evicted) cannot be guaranteed strictly in bounded client memory with zero false positives without persistent server-side deduplication or a monotonic server replay sequence cursor (`seq_id`).

---

## 5. Race-Condition Protections

- **Monotonic Per-Match Update Generation (`matchUpdateGenByMatchId`):** Incremented in `bumpMatchUpdateGen(matchId)` inside `applyWsMatchState()` on every WS match mutation. `hydrateActiveMatchDetailed()` compares pre-fetch `startMatchGen` against `currentMatchGen`; any concurrent WS update (including zero-millisecond / frozen `Date.now()` races) yields `{ status: "superseded_by_ws", detail: null }` and preserves newer WS fields while merging unseen historical events.
- **Same-Tournament Refresh Protection:** `selectTournament()` snapshots `matchUpdateGenByMatchId` before its `fetch()` and preserves any match whose WS generation advanced mid-fetch.
- **Match & Tournament Switch Isolation:** Every async boundary in `hydrateActiveMatchDetailed()`, `selectTournament()`, `loadHub()`, `socket.onopen`, and `socket.onmessage` validates `selectedMatchId`, `tournamentSwitchGen`, `pendingTournamentId`, `connGen === state.wsConnectionGen`, and `activeTournament.id`.
- **Single Active WebSocket & Lifecycle:** `closeActiveWebSocket()` cancels `wsReconnectTimer`, increments `wsConnectionGen`, sets `wsClosingIntentionally = true`, and closes any existing socket before opening a new room subscription. Unexpected closes use bounded exponential backoff (`1000 ms` up to `16000 ms`), reset retry counters on `onopen` (and on intentional room switches), and re-hydrate REST state upon reconnection.

---

## 6. Test Cases Added / Updated

- **`tests/test_phase2c_ws_resilience.py`:**
  - `test_ws_event_ids_are_stable_and_lifecycle_corrections_broadcast`: Verifies stable persisted IDs across `match_status_updated`, `veto_update`, `score_update`, `match_completed` (plus `409` on repeat completion), and `result_corrected` across both match and tournament WS rooms without secret leakage.
  - `test_failed_commit_produces_no_websocket_broadcast`: Forces commit failure on `/events`, `/status`, and `/veto`, verifying zero WS broadcasts and zero persisted veto rows.
  - `test_portal_js_deduplication_room_switching_and_reconnect_hydration`: Verifies initial REST hydration, duplicate event suppression, `MAX_SEEN_EVENT_IDS <= 300` bound, single-socket room switching, stale `onclose` callback rejection, exponential backoff reconnect + REST re-hydration, post-eviction retained blocking, failed `onmessage` retryability, slow REST vs. newer WS preservation, delayed previous-match hydration discard, and tournament switch scope reset.
  - `test_portal_js_review_hardening_eviction_stale_generation_and_tournament_switch`: Verifies `MatchEvent` and `MapVeto` duplicate suppression (via both `isEventSeen` and WS re-delivery) after 325 evicting events and `/tournaments/{id}` refresh (while preserving `.events` and leaving unrelated IDs unblocked), all 5 stale-event scenarios (HTTP 500, fetch throw, match switch mid-hydration, retry recovery, successful stale hydration), same-millisecond frozen `Date.now()` generation guard, delayed `t-1` async callbacks failing to pollute `t-2`, and background WS refresh yielding to an in-flight user tournament switch.
- **`tests/test_match_lifecycle_and_corrections.py`:**
  - Restored deterministic `session.flush()` ordering for non-parity feeder renumbering and `restore_session` before the `failing_commit()` rollback check in `test_slot_consistency_non_parity_feeders_opposite_slot_untouched_and_rollback`.

---

## 7. Exact Verification Commands & Results

Executed after the final code/test edits:

1. `node --check app/static/js/portal.js` -> **Exit code `0`**
2. `uv run ruff check .` -> **`All checks passed!`** (Exit code `0`)
3. `uv run pytest -v` -> **`29 passed, 1 warning in 13.33s`** (Exit code `0`; `0` failed, `0` skipped; warning is the pre-existing `StarletteDeprecationWarning` for `httpx` in `tests/test_match_detail_api.py:5`)
4. `git diff --check` -> **Exit code `0`** (no whitespace/conflict marker errors; Windows LF->CRLF notices only)

---

## 8. Remaining Limitations & Risks

1. **Redis Pub/Sub Delivery Semantics:** Without a transactional outbox, a process crash or Redis outage immediately after PostgreSQL `commit()` can still drop the live Pub/Sub broadcast; clients reconcile missed events on WebSocket reconnect or refresh via `GET /api/v1/matches/{match_id}`.
2. **Client Test Harness vs. Live Browser:** JS concurrency/resilience tests run in Node (`C:\Program Files\nodejs\node.exe`) with mocked DOM, `WebSocket`, and `fetch` rather than automated multi-tab Chromium execution against live PostgreSQL + Redis.
3. **Database Concurrency Semantics:** Automated pytest suites run against SQLite (`sqlite+aiosqlite:///:memory:`), which does not enforce PostgreSQL `SELECT ... FOR UPDATE` row-level locking semantics.
4. **Pre-existing Untracked Review Bundle:** `phase2c_complete_review.txt` (generated prior to the later Phase 2C review fixes) remains stale relative to the final `portal.js` and test updates if referenced directly.
