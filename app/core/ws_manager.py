import asyncio
import logging
from collections import defaultdict

from fastapi import WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)


class ConnectionManager:
    """Room-scoped WebSocket connection manager keyed by channel/room ID."""

    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, room_id: str, websocket: WebSocket) -> None:
        """Accept a WebSocket connection and register it to a room."""
        await websocket.accept()
        async with self._lock:
            self._rooms[room_id].add(websocket)
        logger.debug("WebSocket connected to room %s", room_id)

    async def disconnect(self, room_id: str, websocket: WebSocket) -> None:
        """Remove a WebSocket client from a room."""
        async with self._lock:
            room = self._rooms.get(room_id)
            if room is not None:
                room.discard(websocket)
                if not room:
                    self._rooms.pop(room_id, None)
        logger.debug("WebSocket disconnected from room %s", room_id)

    async def broadcast(self, room_id: str, message: str) -> None:
        """Fan out a serialized JSON telemetry payload to all clients in a room."""
        async with self._lock:
            clients = list(self._rooms.get(room_id, ()))

        if not clients:
            return

        stale_clients: list[WebSocket] = []
        for client in clients:
            try:
                await client.send_text(message)
            except (WebSocketDisconnect, RuntimeError, OSError):
                stale_clients.append(client)

        if stale_clients:
            async with self._lock:
                room = self._rooms.get(room_id)
                if room is not None:
                    for client in stale_clients:
                        room.discard(client)
                    if not room:
                        self._rooms.pop(room_id, None)

    async def broadcast_to_match(self, match_id: str, message: str) -> None:
        """Broadcast to a match room (backwards-compatible helper)."""
        room_key = match_id if match_id.startswith("match:") else f"match:{match_id}"
        await self.broadcast(room_key, message)

    def active_connection_count(self, room_id: str) -> int:
        """Return the number of active subscribers for a room."""
        return len(self._rooms.get(room_id, ()))
