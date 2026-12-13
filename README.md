# Multi-Game Esports Tournament & Live Telemetry Hub

Standalone, real-time backend service and public portal UI for multi-game esports tournaments (**CODM**, **BGMI**, **Free Fire**, **FIFA / EA FC**, and **Smash Karts**) powered by **FastAPI**, **WebSockets**, **Redis Pub/Sub**, and **PostgreSQL**.

## Architecture & Three Scoring Engines

1. **Engine 1 — Head-to-Head Elimination (`codm`, `fifa`)** (`app/services/bracket_engine.py`, `app/services/veto_engine.py`):
   - Generates seeded single-elimination binary match trees for 4, 8, or 16 teams (`#1 vs #8`, `#4 vs #5`, `#2 vs #7`, `#3 vs #6`) with atomic winner auto-advancement.
   - Enforces strict alternating `BO1`/`BO3`/`BO5` map veto sequences when `veto_enabled=True` (`codm`), and supports direct scoreline updates and completion without vetoes when `veto_enabled=False` (`fifa`).
2. **Engine 2 — Battle Royale Squad Points (`bgmi`, `free_fire`)** (`app/services/lobby_engine.py`):
   - Creates multi-lobby Battle Royale matches (`POST /api/v1/tournaments/{id}/lobbies`) and computes `placement_points + kill_points` from `rules_config` (`1 pt/kill`, WWCD/Booyah win tracking).
   - Aggregates cumulative tournament standings sorted by `total_points`, then `wins`, then `kills`, and broadcasts `standings_update` over Redis Pub/Sub.
3. **Engine 3 — Solo Free-For-All Lobby (`smash_karts`)** (`app/services/lobby_engine.py`):
   - Supports 8–12 solo players per deathmatch lobby using the lobby/standings endpoints and ranks players by cumulative lobby points and kills.
4. **Real-Time Telemetry Layer** (`app/core/redis.py`, `app/core/ws_manager.py`):
   - Commits every state mutation to PostgreSQL first, then publishes typed JSON `TelemetryEvent` envelopes to Redis channels `match:{match_id}` and `tournament:{tournament_id}` for cross-worker WebSocket fan-out.
5. **Discord Notifications** (`app/services/discord_notifier.py`):
   - Dispatches non-blocking webhook embeds via FastAPI `BackgroundTasks` on bracket generation and match completion when `DISCORD_WEBHOOK_URL` is configured.

## Custom Lobby Scoring

Battle Royale and Solo Free-For-All lobbies for **BGMI**, **Free Fire**, and **Smash Karts** support both tournament/game defaults and per-match scoring overrides (`uses_default_scoring=false`) with:

- **Configurable placement points** and **configurable kill points** per lobby.
- **Supported placement limits** (`supported_placements` cutoff rules and tournament participant limits).
- **Verified scoring snapshots** frozen atomically on completion (`scoring_snapshot` and `scoring_locked_at`) to prevent retroactive recalculation of historical results.

See the [Custom Lobby Scoring Documentation](docs/CUSTOM_SCORING_SYSTEM.md) for rule precedence, legacy lobby protection, API payloads, validation errors, and test instructions.

## Quickstart (Docker Compose)

1. Copy `.env.example` to `.env` if you want custom settings (optional):
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL, Redis, run Alembic migrations, and launch the FastAPI service:
   ```bash
   docker-compose up --build
   ```
3. Open the Multi-Game Public Hub at [http://127.0.0.1:8000/](http://127.0.0.1:8000/) (or `/demo`) and API docs at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).
4. Seed all 5 games at once:
   ```bash
   docker-compose exec api python scripts/seed_demo.py
   ```
   Or click **+ Seed All 5 Games** directly in the portal UI.

## Multi-Game Public Hub & Live WebSocket Testing

1. Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) (or `http://127.0.0.1:8000/demo`) in **two browser tabs side by side**.
2. Click **+ Seed All 5 Games** to populate **CODM**, **BGMI**, **Free Fire**, **FIFA / EA FC**, and **Smash Karts**.
3. Select the same tournament card in both tabs and confirm the green **Connected** badge (`WS /ws/tournaments/{tournament_id}`).
4. Use the Referee panel in Tab 1 to submit a CODM map veto, a FIFA scoreline, a BGMI/Free Fire BR lobby result sheet, or Smash Karts solo lobby scores—Tab 2 updates brackets, standings, and the live JSON feed in real time.

## Local Development & Testing

```bash
uv sync --dev
uv run ruff check .
uv run pytest -v
```

Running Alembic migrations against PostgreSQL:

```bash
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

## API & WebSocket Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Multi-Game Public Hub UI |
| `GET` | `/demo` | Alias for Multi-Game Public Hub UI |
| `GET` | `/health` | Verifies PostgreSQL and Redis connectivity |
| `POST` | `/api/v1/demo/seed` | Seed all 5 demo tournaments (CODM, BGMI, Free Fire, FIFA, Smash Karts) |
| `GET` | `/api/v1/tournaments` | List all tournaments (supports `?game_title=`) |
| `POST` | `/api/v1/tournaments` | Create a tournament with game-specific rules & map pool |
| `GET` | `/api/v1/tournaments/{id}` | Retrieve tournament metadata, teams, bracket, lobbies, and standings |
| `GET` | `/api/v1/tournaments/{id}/standings` | Retrieve cumulative BR / FFA leaderboard |
| `POST` | `/api/v1/tournaments/{id}/teams` | Register a seeded team, squad, or solo player (`409` on duplicate seed) |
| `POST` | `/api/v1/tournaments/{id}/generate-bracket` | Generate seeded single-elimination bracket (`head_to_head`) |
| `POST` | `/api/v1/tournaments/{id}/lobbies` | Create a Battle Royale or Solo FFA lobby |
| `POST` | `/api/v1/lobbies/{lobby_id}/results` | Submit placements + kills and broadcast updated standings |
| `POST` | `/api/v1/matches/{id}/veto` | Submit a map ban or pick (`veto_enabled=True` only) |
| `POST` | `/api/v1/matches/{id}/events` | Append a live score update or round/map win event |
| `POST` | `/api/v1/matches/{id}/complete` | Finalize match winner and advance bracket atomically |
| `WS` | `/ws/matches/{match_id}` | Subscribe to live match telemetry events |
| `WS` | `/ws/tournaments/{tournament_id}` | Subscribe to live tournament-wide bracket & standings updates |
