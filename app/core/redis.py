import asyncio
import contextlib
import logging
from uuid import UUID

import redis.asyncio as aioredis
from redis.exceptions import RedisError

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
    """Manages Redis Pub/Sub with graceful fallback to in-memory WebSocket broadcast."""

    def __init__(self, redis_client: aioredis.Redis, ws_manager: ConnectionManager) -> None:
        self.redis = redis_client
        self.ws_manager = ws_manager
        self._listener_task: asyncio.Task[None] | None = None
        self._pubsub: aioredis.client.PubSub | None = None
        self._running = False
        self.redis_available = False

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
        """Check Redis connectivity without raising on connection errors."""
        try:
            ok = bool(await self.redis.ping())
            self.redis_available = ok
        except (RedisError, OSError):
            self.redis_available = False
            return False
        else:
            return ok

    async def _publish(self, channel: str, event: TelemetryEvent) -> int:
        payload = event.model_dump_json()
        if self.redis_available:
            try:
                return int(await self.redis.publish(channel, payload))
            except (RedisError, OSError) as exc:
                logger.warning(
                    "Redis publish failed on %s; falling back to in-memory broadcast: %s",
                    channel,
                    exc,
                )
                self.redis_available = False

        await self.ws_manager.broadcast(channel, payload)
        return self.ws_manager.active_connection_count(channel)

    async def publish_match_event(self, match_id: UUID | str, event: TelemetryEvent) -> int:
        """Publish a typed JSON telemetry envelope to the match channel."""
        return await self._publish(match_channel(match_id), event)

    async def publish_tournament_event(
        self,
        tournament_id: UUID | str,
        event: TelemetryEvent,
    ) -> int:
        """Publish a typed JSON telemetry envelope to the tournament channel."""
        return await self._publish(tournament_channel(tournament_id), event)

    async def start_listener(self) -> None:
        """Subscribe to match:* and tournament:* channels or fall back to in-memory mode."""
        if self._listener_task is not None and not self._listener_task.done():
            return
        try:
            if not await self.redis.ping():
                raise OSError("Redis ping returned False")
            self._pubsub = self.redis.pubsub()
            await self._pubsub.psubscribe(
                f"{MATCH_CHANNEL_PREFIX}*",
                f"{TOURNAMENT_CHANNEL_PREFIX}*",
            )
            self.redis_available = True
            self._running = True
            self._listener_task = asyncio.create_task(
                self._listen_loop(),
                name="redis-telemetry-pubsub-listener",
            )
        except (RedisError, OSError) as exc:
            logger.warning(
                "Redis unavailable; using in-memory WebSocket broadcast fallback: %s",
                exc,
            )
            self.redis_available = False
            self._running = False
            if self._pubsub is not None:
                with contextlib.suppress(Exception):
                    await self._pubsub.aclose()
                self._pubsub = None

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
        except (RedisError, OSError) as exc:
            logger.warning("Redis Pub/Sub disconnected; switching to in-memory fallback: %s", exc)
            self.redis_available = False
        except Exception:
            logger.exception("Redis Pub/Sub listener encountered an unexpected error.")
            self.redis_available = False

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
