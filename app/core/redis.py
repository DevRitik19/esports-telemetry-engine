import asyncio
import contextlib
import logging
from uuid import UUID

import redis.asyncio as aioredis

from app.core.ws_manager import ConnectionManager
from app.schemas.events import TelemetryEvent

logger = logging.getLogger(__name__)

MATCH_CHANNEL_PREFIX = "match:"
TOURNAMENT_CHANNEL_PREFIX = "tournament:"


def match_channel(match_id: UUID | str) -> str:
    """Return the Redis Pub/Sub channel name for a given match."""
    return f"{MATCH_CHANNEL_PREFIX}{match_id}"


def tournament_channel(tournament_id: UUID | str) -> str:
    """Return the Redis Pub/Sub channel name for a given tournament."""
    return f"{TOURNAMENT_CHANNEL_PREFIX}{tournament_id}"


class RedisPubSubManager:
    """Manages Redis connection pooling, event publishing, and WebSocket fan-out."""

    def __init__(self, redis_client: aioredis.Redis, ws_manager: ConnectionManager) -> None:
        self.redis = redis_client
        self.ws_manager = ws_manager
        self._listener_task: asyncio.Task[None] | None = None
        self._pubsub: aioredis.client.PubSub | None = None
        self._running = False

    @classmethod
    def from_url(cls, redis_url: str, ws_manager: ConnectionManager) -> "RedisPubSubManager":
        """Create a RedisPubSubManager backed by a Redis URL connection pool."""
        client = aioredis.from_url(
            redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
        return cls(redis_client=client, ws_manager=ws_manager)

    async def ping(self) -> bool:
        """Check Redis connectivity."""
        return bool(await self.redis.ping())

    async def publish_match_event(self, match_id: UUID | str, event: TelemetryEvent) -> int:
        """Publish a typed JSON telemetry envelope to the match Redis channel."""
        channel = match_channel(match_id)
        payload = event.model_dump_json()
        return await self.redis.publish(channel, payload)

    async def publish_tournament_event(
        self,
        tournament_id: UUID | str,
        event: TelemetryEvent,
    ) -> int:
        """Publish a typed JSON telemetry envelope to the tournament Redis channel."""
        channel = tournament_channel(tournament_id)
        payload = event.model_dump_json()
        return await self.redis.publish(channel, payload)

    async def start_listener(self) -> None:
        """Subscribe to match:* and tournament:* channels and start background fan-out."""
        if self._listener_task is not None and not self._listener_task.done():
            return
        self._pubsub = self.redis.pubsub()
        await self._pubsub.psubscribe(
            f"{MATCH_CHANNEL_PREFIX}*",
            f"{TOURNAMENT_CHANNEL_PREFIX}*",
        )
        self._running = True
        self._listener_task = asyncio.create_task(
            self._listen_loop(),
            name="redis-telemetry-pubsub-listener",
        )

    async def _listen_loop(self) -> None:
        """Forward published Redis match/tournament messages to local WebSocket rooms."""
        assert self._pubsub is not None
        try:
            while self._running:
                message = await self._pubsub.get_message(
                    ignore_subscribe_messages=True,
                    timeout=0.1,
                )
                if message is None:
                    await asyncio.sleep(0.01)
                    continue

                if message.get("type") != "pmessage":
                    continue

                channel = message.get("channel")
                data = message.get("data")
                if not isinstance(channel, str) or not isinstance(data, str):
                    continue

                if channel.startswith((MATCH_CHANNEL_PREFIX, TOURNAMENT_CHANNEL_PREFIX)):
                    await self.ws_manager.broadcast(channel, data)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Redis Pub/Sub listener encountered an unexpected error.")

    async def stop(self, close_client: bool = True) -> None:
        """Stop the background subscriber task and clean up Redis resources."""
        self._running = False
        if self._listener_task is not None:
            self._listener_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._listener_task
            self._listener_task = None

        if self._pubsub is not None:
            with contextlib.suppress(Exception):
                await self._pubsub.punsubscribe(
                    f"{MATCH_CHANNEL_PREFIX}*",
                    f"{TOURNAMENT_CHANNEL_PREFIX}*",
                )
                await self._pubsub.aclose()
            self._pubsub = None

        if close_client:
            with contextlib.suppress(Exception):
                await self.redis.aclose()
