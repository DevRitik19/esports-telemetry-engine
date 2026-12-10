import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.api.v1.demo import router as demo_router
from app.api.v1.lobbies import router as lobbies_router
from app.api.v1.matches import router as matches_router
from app.api.v1.tournaments import router as tournaments_router
from app.api.v1.ws import router as ws_router
from app.core.config import get_settings
from app.core.redis import RedisPubSubManager
from app.core.ws_manager import ConnectionManager

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize WebSocket room manager and start/stop Redis Pub/Sub listener."""
    settings = get_settings()
    if not hasattr(app.state, "ws_manager"):
        app.state.ws_manager = ConnectionManager()

    owns_redis = False
    if not hasattr(app.state, "redis_pubsub"):
        app.state.redis_pubsub = RedisPubSubManager.from_url(
            settings.REDIS_URL,
            app.state.ws_manager,
        )
        owns_redis = True

    try:
        await app.state.redis_pubsub.start_listener()
    except (RedisError, OSError) as exc:
        logger.warning("Redis Pub/Sub listener could not start on boot: %s", exc)

    try:
        yield
    finally:
        await app.state.redis_pubsub.stop(close_client=owns_redis)


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()
    application = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description=(
            "Standalone real-time backend service for esports tournament brackets, "
            "stateful map vetoes, and Redis-backed WebSocket match telemetry."
        ),
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(tournaments_router, prefix="/api/v1")
    application.include_router(matches_router, prefix="/api/v1")
    application.include_router(lobbies_router, prefix="/api/v1")
    application.include_router(demo_router, prefix="/api/v1")
    application.include_router(ws_router)

    static_dir = Path(__file__).resolve().parent / "static"
    application.mount("/static", StaticFiles(directory=str(static_dir)), name="static")
    hub_html_path = static_dir / "index.html"

    @application.middleware("http")
    async def add_static_revalidation_headers(request: Request, call_next):
        """Ensure browsers revalidate HTML, CSS, JS, and artwork assets on reload."""
        response = await call_next(request)
        path = request.url.path
        if path in {"/", "/demo"} or path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-cache, must-revalidate")
        return response

    @application.get(
        "/",
        tags=["Portal"],
        summary="Serve the Multi-Game Esports Public Hub UI",
        include_in_schema=False,
    )
    @application.get(
        "/demo",
        tags=["Portal"],
        summary="Serve the Multi-Game Esports Public Hub UI",
        include_in_schema=False,
    )
    async def public_hub_portal() -> FileResponse:
        """Serve the responsive multi-game live telemetry hub."""
        return FileResponse(hub_html_path, media_type="text/html")

    @application.get("/health", tags=["Health"], summary="Verify PostgreSQL and Redis connectivity")
    async def health_check(session: Annotated[AsyncSession, Depends(get_db)]) -> JSONResponse:
        db_status = "ok"
        redis_status = "ok"
        healthy = True

        try:
            await session.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError) as exc:
            db_status = f"error: {exc.__class__.__name__}"
            healthy = False

        try:
            redis_pubsub: RedisPubSubManager = application.state.redis_pubsub
            if not await redis_pubsub.ping():
                redis_status = "fallback"
        except (RedisError, OSError):
            redis_status = "fallback"

        body: dict[str, Any] = {
            "status": "ok" if healthy else "degraded",
            "database": db_status,
            "redis": redis_status,
        }
        code = status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(status_code=code, content=body)

    return application


app = create_app()
