# Esports Telemetry Engine

Standalone, real-time backend service for esports tournament brackets, stateful map vetoes, and live match telemetry powered by **FastAPI**, **WebSockets**, **Redis Pub/Sub**, and **PostgreSQL**.

## Architecture Overview

- **Bracket Engine (`app/services/bracket_engine.py`)**: Generates seeded single-elimination binary match trees for 4, 8, or 16 teams (`#1 vs #8`, `#4 vs #5`, `#2 vs #7`, `#3 vs #6`) and executes atomic PostgreSQL transactions to finalize winners and auto-advance them into parent matches.
- **Stateful Map Veto Engine (`app/services/veto_engine.py`)**: Enforces strict alternating turn order for `BO1` and `BO3` 7-map veto sequences, rejecting out-of-turn requests (`403 Forbidden`) and invalid/duplicate maps (`400 Bad Request`), and auto-assigning the 7th map as `decider`.
- **Real-Time Telemetry Layer (`app/core/redis.py`, `app/core/ws_manager.py`)**: Every match mutation commits to PostgreSQL first, then publishes a typed JSON `TelemetryEvent` envelope to Redis channel `match:{match_id}`. FastAPI's background `psubscribe("match:*")` listener fans out updates to connected WebSocket clients across worker instances.
- **Discord Notifications (`app/services/discord_notifier.py`)**: Dispatches non-blocking webhook embeds via FastAPI `BackgroundTasks` when brackets go live or matches conclude (if `DISCORD_WEBHOOK_URL` is set).

## Quickstart (Docker Compose)

1. Copy `.env.example` to `.env` if you want custom settings (optional):
   ```bash
   cp .env.example .env
   ```
2. Start PostgreSQL, Redis, run Alembic migrations, and launch the FastAPI service:
   ```bash
   docker-compose up --build
   ```
3. Open interactive API documentation at [http://localhost:8000/docs](http://localhost:8000/docs).
4. Seed a sample 8-team CODM tournament:
   ```bash
   docker-compose exec api python scripts/seed_demo.py
   ```

## Local Development & Testing

Using `uv`:

```bash
uv sync --dev
uv run pytest -v
```

Running Alembic migrations against a local PostgreSQL instance:

```bash
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

## Interactive Live Telemetry Playground

Once the server is running (via `docker-compose up --build` or `uv run uvicorn app.main:app --reload`), you can test real-time WebSocket broadcasts visually in your browser:

1. Open [http://127.0.0.1:8000/demo](http://127.0.0.1:8000/demo) in **two browser tabs side by side** and select the same tournament and match (or click **+ Seed 8-Team Demo** if none exist).
2. Confirm both tabs show the green **Connected** badge for `WS /ws/matches/{match_id}`.
3. Submit a map ban/pick, live score update, or match winner in Tab 1 and watch Tab 2 receive the live JSON telemetry event and update its scoreboard immediately.

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Verifies PostgreSQL and Redis connectivity |
| `GET` | `/demo` | Interactive dark-mode WebSocket telemetry playground |
| `GET` | `/api/v1/tournaments` | List all tournaments |
| `POST` | `/api/v1/tournaments` | Create a tournament and ordered map pool |
| `GET` | `/api/v1/tournaments/{id}` | Retrieve tournament metadata, teams, and bracket tree |
| `POST` | `/api/v1/tournaments/{id}/teams` | Register a seeded team (`409` on duplicate seed) |
| `POST` | `/api/v1/tournaments/{id}/generate-bracket` | Generate seeded single-elimination bracket |
| `POST` | `/api/v1/matches/{id}/veto` | Submit a map ban or pick in strict turn order |
| `POST` | `/api/v1/matches/{id}/events` | Append a live score update or round/map win event |
| `POST` | `/api/v1/matches/{id}/complete` | Finalize match winner and advance bracket atomically |
| `WS` | `/ws/matches/{match_id}` | Subscribe to live match telemetry events |
