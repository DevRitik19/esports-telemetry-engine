from collections.abc import AsyncGenerator

from fastapi import Request, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.redis import RedisPubSubManager
from app.core.ws_manager import ConnectionManager
from app.db.session import get_db_session


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async SQLAlchemy session."""
    async for session in get_db_session():
        yield session


def get_app_settings() -> Settings:
    """Return application settings."""
    return get_settings()


def get_redis_pubsub(request: Request) -> RedisPubSubManager:
    """Return the application-scoped Redis Pub/Sub manager."""
    return request.app.state.redis_pubsub


def get_ws_manager(websocket: WebSocket) -> ConnectionManager:
    """Return the application-scoped WebSocket connection manager."""
    return websocket.app.state.ws_manager
