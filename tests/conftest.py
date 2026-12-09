from collections.abc import AsyncGenerator

import fakeredis.aioredis
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db
from app.core.config import get_settings
from app.core.redis import RedisPubSubManager
from app.core.ws_manager import ConnectionManager
from app.db.base import Base
from app.main import create_app


@pytest.fixture
async def db_session_factory():
    """Create an isolated in-memory SQLite async engine and session factory."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.fixture
async def db_session(db_session_factory) -> AsyncGenerator[AsyncSession, None]:
    """Provide an async session for service-level tests."""
    async with db_session_factory() as session:
        yield session


@pytest.fixture
def fake_redis_server():
    """Shared FakeRedis server instance for Pub/Sub across connections."""
    return fakeredis.FakeServer()


@pytest.fixture
async def test_app(db_session_factory, fake_redis_server):
    """Build a FastAPI app wired to in-memory SQLite and FakeRedis."""
    app = create_app()
    ws_manager = ConnectionManager()
    redis_client = fakeredis.aioredis.FakeRedis(
        server=fake_redis_server,
        decode_responses=True,
    )
    redis_pubsub = RedisPubSubManager(redis_client=redis_client, ws_manager=ws_manager)
    app.state.ws_manager = ws_manager
    app.state.redis_pubsub = redis_pubsub

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    yield app

    await redis_client.aclose()


@pytest.fixture
def admin_headers() -> dict[str, str]:
    """Default POC admin headers for authenticated write endpoints."""
    return {"X-Admin-Key": get_settings().ADMIN_API_KEY}


@pytest.fixture
async def client(test_app, admin_headers) -> AsyncGenerator[AsyncClient, None]:
    """HTTPX AsyncClient against the configured test FastAPI application."""
    await test_app.state.redis_pubsub.start_listener()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=test_app),
            base_url="http://test",
            headers=admin_headers,
        ) as ac:
            yield ac
    finally:
        await test_app.state.redis_pubsub.stop(close_client=False)
