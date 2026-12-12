# Custom Lobby Scoring System

This document describes the **Match-Specific Lobby Scoring System** implemented in the SideQuest SIG Esports Telemetry Engine for multi-participant Battle Royale and Free-For-All (FFA) lobbies.

---

## 1. Overview and Supported Game Modes

Each lobby (`lobbies` table in `app/models/lobby.py`) can either inherit its tournament/game default scoring rules (`uses_default_scoring = true`) or override them with match-specific rules (`uses_default_scoring = false`, `scoring_config = {...}`). Once a lobby's results are recorded, the exact effective formula is frozen into an immutable `scoring_snapshot` so later edits to tournament defaults never retroactively alter completed match results.

Lobby scoring applies exclusively to tournaments whose `format_type` is in `LOBBY_FORMATS = {"battle_royale", "ffa_lobby"}` (`app/services/lobby_engine.py`):

| `game_title` | Display Name | `format_type` | `veto_enabled` | Default `win_label` | Participant Limits in Preset |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `bgmi` | BGMI | `battle_royale` | `false` | `WWCD` | — |
| `free_fire` | Free Fire | `battle_royale` | `false` | `Booyah` | — |
| `smash_karts` | Smash Karts | `ffa_lobby` | `false` | `Wins` | `min_players: 8`, `max_players: 12` |

Head-to-head titles (`codm`, `fifa` with `format_type = "head_to_head"`) use bracket matches (`matches`) instead of lobbies; calling lobby creation or result-submission endpoints for them returns `400 Bad Request`.

---

## 2. Default and Custom Scoring Configurations

### Default Game Presets (`app/core/presets.py`)

When a tournament does not specify custom `rules_config` scoring keys, `GAME_PRESETS` provides the fallback defaults:

| Preset | `kill_points` | `supported_placements` (derived from keys) | `placement_points` |
| :--- | :--- | :--- | :--- |
| `bgmi` | `1` | Top 8 | `#1: 10`, `#2: 6`, `#3: 5`, `#4: 4`, `#5: 3`, `#6: 2`, `#7: 1`, `#8: 1` |
| `free_fire` | `1` | Top 10 | `#1: 12`, `#2: 9`, `#3: 8`, `#4: 7`, `#5: 6`, `#6: 5`, `#7: 4`, `#8: 3`, `#9: 2`, `#10: 1` |
| `smash_karts` | `1` | Top 8 | `#1: 10`, `#2: 7`, `#3: 5`, `#4: 4`, `#5: 3`, `#6: 2`, `#7: 1`, `#8: 1` |

When a tournament provides `rules_config` with `kill_points` or a non-empty `placement_points` map, tournament defaults take precedence over `GAME_PRESETS` (see `_resolve_default_rules_dict()` in `app/services/lobby_engine.py`).

### Custom Per-Lobby Configuration (`app/schemas/scoring.py`)

To override scoring for an individual lobby, set `uses_default_scoring = false` and supply `scoring_config` validated by `LobbyScoringConfig`:

```json
{
  "kill_points": 2,
  "supported_placements": 4,
  "placement_points": {
    "1": 15,
    "2": 12,
    "3": 9,
    "4": 6
  }
}
```

- `kill_points`: Non-negative integer points awarded per elimination (`default: 1`).
- `supported_placements`: Integer `N` between `1` and `128` (`MAX_SUPPORTED_PLACEMENTS`).
- `placement_points`: Object mapping ranks `"1"` through `str(N)` to non-negative integers.

---

## 3. Placement Points, Kill Points, and Placement Cutoff

Per-participant match points are computed by `calculate_lobby_points(placement, kills, rules_config)` in `app/services/lobby_engine.py`:

1. **Elimination points:**
   `kill_points = kills * rules_config.get("kill_points", 1)`
2. **Placement points and cutoff:**
   - If `supported_placements` is present as an integer (`not bool`) and `placement > supported_placements`, **`placement_points = 0`** — even if the `placement_points` map contains a key beyond that cutoff.
   - Otherwise, `placement_points` is read from `placement_points[str(placement)]` (falling back to integer key lookup or `0` if absent).
   - Participants finishing outside Top `N` still receive a valid finishing `placement` (`1..len(results)`) and full `kill_points`; only their `placement_points` is zeroed.
3. **Win flag:**
   `wins = 1 if placement == 1 else 0`
4. **Match total:**
   `total_points = placement_points + kill_points`

In `_resolve_default_rules_dict()`, if a tournament's `rules_config` omits `supported_placements`, the engine derives `supported_placements` from the highest numeric rank key (or entry count) in `placement_points`.

---

## 4. Scoring Resolution Precedence

During `record_lobby_results()`, `_resolve_lobby_scoring_rules(lobby, tournament)` resolves active scoring rules in strict 4-step order and returns `(active_rules, should_freeze_snapshot)`:

1. **Completed lobby with verified snapshot (`lobby.status == "completed"`):**
   Reuses `lobby.scoring_snapshot` directly (`should_freeze_snapshot = False`), provided it is a `dict`, `snapshot.get("provenance") != "legacy_unknown"`, and `snapshot.get("verified") is True`. Otherwise raises `409 Conflict`.
2. **Pending lobby with match-specific custom rules (`lobby.uses_default_scoring == False`):**
   Re-validates `lobby.scoring_config` with `LobbyScoringConfig.model_validate(...)` and `validate_lobby_scoring_against_tournament(...)`, returning `"provenance": "custom"`, `"verified": True`, and `should_freeze_snapshot = True`. Missing or malformed `scoring_config` raises `409 Conflict` — it **never** falls back to tournament defaults.
3. **Pending lobby using defaults with tournament rules (`uses_default_scoring == True`):**
   Rejects with `409 Conflict` if `lobby.scoring_config` is unexpectedly non-null. Otherwise calls `_resolve_default_rules_dict(tournament)`, using `tournament.rules_config` if it defines `kill_points` or non-empty `placement_points` (`"provenance": "tournament_default"`, `should_freeze_snapshot = True`).
4. **Game preset fallback (`GAME_PRESETS`):**
   If `tournament.rules_config` does not supply scoring rules, `_resolve_default_rules_dict()` uses `get_game_preset(tournament.game_title).rules_config` (`"provenance": "game_preset"`, `should_freeze_snapshot = True`).

---

## 5. Immutable Scoring Snapshots and Provenance

### Storage Model (`app/models/lobby.py`)

`Lobby` stores four scoring columns (using `JSON` with `JSONB` variant on PostgreSQL and timezone-aware timestamps):

| Column | Type | Purpose |
| :--- | :--- | :--- |
| `uses_default_scoring` | `Boolean` (`default=True`, `nullable=False`) | Distinguishes default inheritance from per-lobby overrides. |
| `scoring_config` | `JSON` / `JSONB` (`nullable=True`) | Custom `LobbyScoringConfig` provided at lobby creation. |
| `scoring_snapshot` | `JSON` / `JSONB` (`nullable=True`) | Frozen rule set recorded atomically on first completion. |
| `scoring_locked_at` | `DateTime(timezone=True)` (`nullable=True`) | UTC timestamp when `scoring_snapshot` was locked. |

### Snapshot Lifecycle

1. **Before completion (`status = "pending"`):**
   `scoring_snapshot` and `scoring_locked_at` remain `null`.
2. **First result submission (`pending -> completed`):**
   Inside `record_lobby_results()`, the `Lobby` row is locked via `SELECT ... FOR UPDATE`. All payload/team/placement checks complete before mutating the ORM instance. Then `lobby.scoring_snapshot`, `lobby.scoring_locked_at = datetime.now(UTC)`, `lobby.status = "completed"`, and replacement `LobbyStanding` rows are persisted and committed atomically. Any error rolls back the transaction without partial writes.
   Example frozen snapshot:
   ```json
   {
     "provenance": "custom",
     "verified": true,
     "kill_points": 2,
     "supported_placements": 4,
     "placement_points": {
       "1": 15,
       "2": 12,
       "3": 9,
       "4": 6
     }
   }
   ```
3. **Result correction on a completed lobby:**
   Re-submitting `POST /api/v1/lobbies/{lobby_id}/results` replaces that lobby's `LobbyStanding` rows using the **existing verified `scoring_snapshot`** (`should_freeze_snapshot = False`). It never overwrites `scoring_snapshot` or `scoring_locked_at`, and is unaffected if `tournament.rules_config` changed later.

### API Provenance (`LobbyRead`)

`build_lobby_read()` exposes two computed read fields (`app/schemas/lobby.py` / `app/services/lobby_engine.py`):

- `scoring_provenance`: `"default" | "custom" | "snapshot" | "legacy_unknown"`
  - `"snapshot"`: `scoring_snapshot` is a dict with `verified is True` and `provenance != "legacy_unknown"`.
  - `"legacy_unknown"`: snapshot is `"legacy_unknown"`/`verified != True`, or `status == "completed"` without a snapshot.
  - `"custom"`: pending lobby with `uses_default_scoring == False` (or non-null `scoring_config`).
  - `"default"`: pending lobby with `uses_default_scoring == True` and `scoring_config is None`.
- `effective_scoring_config`: Returns `scoring_snapshot` for `"snapshot"`, `scoring_config` for `"custom"`, resolved default rules for `"default"`, and `null` for `"legacy_unknown"`.

---

## 6. Legacy Unverified Lobby Protection

Migration `alembic/versions/4f8c1d9e2a10_add_lobby_scoring_config_foundation.py` is **forward-only** (`downgrade()` raises `NotImplementedError`) and guarantees zero silent recalculation of pre-existing matches:

- **Existing `lobby_standings` are never touched** during migration.
- Pre-existing lobbies with `status = 'completed'` and `scoring_snapshot IS NULL` are backfilled with:
  ```json
  {
    "provenance": "legacy_unknown",
    "verified": false,
    "source": "pre_phase_a_migration"
  }
  ```
  and `scoring_locked_at = COALESCE(completed_at, created_at)`.
- `build_lobby_read()` returns `scoring_provenance = "legacy_unknown"` and `effective_scoring_config = null` instead of guessing current tournament defaults.
- Attempting to re-submit results via `POST /api/v1/lobbies/{lobby_id}/results` for a `legacy_unknown` lobby (or any completed lobby whose `scoring_snapshot` lacks `"verified": true`) fails with `409 Conflict`:
  `"Cannot silently recalculate legacy completed lobby results without a verified scoring snapshot."`

---

## 7. Cumulative Leaderboard Calculation

`compute_cumulative_standings(teams, standings_rows)` in `app/services/lobby_engine.py` aggregates all persisted `LobbyStanding` rows in a tournament per registered `Team`:

- `matches_played`: count of `LobbyStanding` rows for the team
- `wins`: sum of `row.wins`
- `placement_points`: sum of `row.placement_points`
- `kills`: sum of `row.kills`
- `kill_points`: sum of `row.kill_points`
- `total_points`: sum of `row.total_points`

Because each lobby's `LobbyStanding` rows were already computed and persisted under that match's own formula (or frozen historical total), tournaments cleanly aggregate totals across mixes of default matches, custom-scored matches, and legacy matches without recalculating history.

Cumulative tie-breaking order (`sorted_teams` key):
1. Highest `total_points` (`-total_points`)
2. Highest `wins` (`-wins`)
3. Highest `kills` (`-kills`)
4. Lowest `team.seed` (`seed` ascending)

---

## 8. API Endpoints and Example Payloads

All routes below are mounted under `/api/v1` in `app/main.py`. Write endpoints require the `X-Admin-Key` header (`require_admin_key` in `app/api/deps.py`); read endpoints are public.

### Create a Lobby (`POST /api/v1/tournaments/{tournament_id}/lobbies`)

**Default scoring request** (`uses_default_scoring` defaults to `true`):
```json
{
  "name": "Match 1 — Erangel",
  "lobby_number": 1,
  "map_name": "Erangel",
  "uses_default_scoring": true
}
```

**Custom scoring request** (`201 Created`):
```json
{
  "name": "Match 2 — Miramar Custom Finals",
  "lobby_number": 2,
  "map_name": "Miramar",
  "uses_default_scoring": false,
  "scoring_config": {
    "kill_points": 2,
    "supported_placements": 4,
    "placement_points": {
      "1": 15,
      "2": 12,
      "3": 9,
      "4": 6
    }
  }
}
```

**Response (`LobbyRead`, `201 Created`):**
```json
{
  "id": "6d2b6c1e-8c9a-4f13-b2a1-1234567890ab",
  "tournament_id": "2c8d4f50-1122-4a33-8b44-abcdef123456",
  "lobby_number": 2,
  "name": "Match 2 — Miramar Custom Finals",
  "map_name": "Miramar",
  "status": "pending",
  "uses_default_scoring": false,
  "scoring_config": {
    "kill_points": 2,
    "supported_placements": 4,
    "placement_points": {
      "1": 15,
      "2": 12,
      "3": 9,
      "4": 6
    }
  },
  "scoring_snapshot": null,
  "scoring_locked_at": null,
  "scoring_provenance": "custom",
  "effective_scoring_config": {
    "kill_points": 2,
    "supported_placements": 4,
    "placement_points": {
      "1": 15,
      "2": 12,
      "3": 9,
      "4": 6
    }
  },
  "created_at": "2026-12-12T10:00:00Z",
  "completed_at": null,
  "results": []
}
```

Publishes a `TelemetryEvent` (`event_type: "standings_update"`) to the tournament WebSocket/Redis channel.

### Submit or Correct Lobby Results (`POST /api/v1/lobbies/{lobby_id}/results`)

**Request (`LobbyResultsSubmit`):**
```json
{
  "results": [
    {
      "team_id": "550e8400-e29b-41d4-a716-446655440001",
      "placement": 1,
      "kills": 6
    },
    {
      "team_id": "550e8400-e29b-41d4-a716-446655440002",
      "placement": 2,
      "kills": 4
    }
  ]
}
```

**Response (`LobbyResultsResponse`, `200 OK`):** returns `{ "lobby": LobbyRead, "standings": CumulativeStandingRead[] }` and broadcasts `event_type: "standings_update"` containing both `lobby` and `standings`.

### Read Endpoints (Public)

- `GET /api/v1/tournaments/{tournament_id}/lobbies` — returns `list[LobbyRead]` ordered by `lobby_number` ascending.
- `GET /api/v1/tournaments/{tournament_id}/standings` — returns `list[CumulativeStandingRead]` sorted by leaderboard tie-breakers.
- `GET /api/v1/tournaments/{tournament_id}` — returns full `TournamentDetailRead` including `lobbies` and `standings`.

---

## 9. Validation Rules and Possible Errors

### Schema Validation Errors (`422 Unprocessable Entity`)

- **`LobbyScoringConfig` (`app/schemas/scoring.py`):**
  - `extra="forbid"` rejects unknown fields.
  - `_parse_non_negative_int()` rejects booleans (`true`/`false`), floats (`2.5`), strings, and negative integers (`< 0`) for `kill_points`, `supported_placements`, and every `placement_points` value.
  - `supported_placements` must satisfy `1 <= supported_placements <= 128`.
  - `placement_points` must be non-empty, with positive integer rank keys (`>= 1`, no bools, no non-digits, no duplicate normalized ranks such as `"1"` and `"01"`), normalized and sorted as strings `"1"`..`str(supported_placements)`.
  - `validate_contiguous_placement_range()` rejects missing ranks in `1..N` and extra rank keys `> N`.
- **`LobbyCreate` (`app/schemas/lobby.py`):**
  - Rejects supplying `scoring_config` when `uses_default_scoring=True`.
  - Rejects omitting `scoring_config` when `uses_default_scoring=False`.
  - `lobby_number >= 1` (if provided); `name` length `1..120` (if provided).
- **`LobbyResultsSubmit`:**
  - `results` must have at least 1 entry; each entry requires `placement >= 1` and `kills >= 0`.

### HTTP Domain & Authorization Errors

| HTTP Status | Condition |
| :--- | :--- |
| `401 Unauthorized` | Missing or invalid `X-Admin-Key` header on `POST` routes. |
| `404 Not Found` | `tournament_id` or `lobby_id` does not exist. |
| `400 Bad Request` | Tournament `format_type` is not in `{"battle_royale", "ffa_lobby"}`; `supported_placements` exceeds tournament `rules_config["max_players"]` or `rules_config["participant_limit"]` (e.g., `13 > 12` for Smash Karts); `scoring_config` provided with `uses_default_scoring=True` or omitted with `False`; results exceed `max_players`; duplicate `team_id`; duplicate `placement`; non-contiguous placements not covering `1..len(results)`; unregistered `team_id` in tournament. |
| `409 Conflict` | Duplicate `lobby_number` within the tournament; re-submitting a completed lobby whose `scoring_snapshot` is missing, non-dict, `"legacy_unknown"`, or `verified != True`; pending custom lobby missing/malformed `scoring_config`; pending default lobby having unexpected `scoring_config` payload or invalid tournament scoring config. |

---

## 10. Testing Instructions

Dedicated automated suites covering scoring validation, engine precedence/snapshots, legacy protection, and frontend modal/preview parity live in `tests/`:

- **Phase A Foundation, Validation, Legacy & Migration (`tests/test_lobby_scoring_foundation.py`):**
  ```powershell
  uv run pytest tests/test_lobby_scoring_foundation.py -v
  ```
  Covers preset integrity, `LobbyScoringConfig`/`LobbyCreate` validation, participant limits (`max_players`), forward-only Alembic migration `4f8c1d9e2a10`, strict snapshot verification cases (`verified=True/False/None`, non-dict, `legacy_unknown`), and validation-before-mutation / rollback safety.

- **Phase B Scoring Engine & Cumulative Standings (`tests/test_lobby_scoring_engine_phase_b.py`):**
  ```powershell
  uv run pytest tests/test_lobby_scoring_engine_phase_b.py -v
  ```
  Covers `calculate_lobby_points()` cutoffs, BGMI/Free Fire/Smash Karts custom scoring, snapshot immutability across tournament rule changes, mixed-rule cumulative leaderboard aggregation, and rollback protection.

- **Phase C Portal UI Parity (`tests/test_lobby_scoring_ui_phase_c.py`):**
  ```powershell
  uv run pytest tests/test_lobby_scoring_ui_phase_c.py -v
  ```
  Covers DOM elements in `app/static/index.html`, Node-based JS harness verification of `app/static/js/portal.js` custom modal validation and live referee preview math against backend API responses, and non-duplicated scoring banners.

- **Run all scoring tests or the entire suite:**
  ```powershell
  uv run pytest tests/test_lobby_scoring_foundation.py tests/test_lobby_scoring_engine_phase_b.py tests/test_lobby_scoring_ui_phase_c.py -v
  uv run pytest -v
  ```
