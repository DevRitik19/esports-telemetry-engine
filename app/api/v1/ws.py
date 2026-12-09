from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.deps import get_ws_manager
from app.core.redis import match_channel, tournament_channel
from app.core.ws_manager import ConnectionManager

router = APIRouter(tags=["WebSockets"])


async def _handle_room_ws(
    websocket: WebSocket,
    room_key: str,
    ws_manager: ConnectionManager,
) -> None:
    await ws_manager.connect(room_key, websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await ws_manager.disconnect(room_key, websocket)


@router.websocket("/ws/matches/{match_id}")
async def match_telemetry_ws(
    websocket: WebSocket,
    match_id: UUID,
    ws_manager: Annotated[ConnectionManager, Depends(get_ws_manager)],
) -> None:
    """Subscribe a client to live Redis-backed telemetry updates for a match."""
    await _handle_room_ws(websocket, match_channel(match_id), ws_manager)


@router.websocket("/ws/tournaments/{tournament_id}")
async def tournament_telemetry_ws(
    websocket: WebSocket,
    tournament_id: UUID,
    ws_manager: Annotated[ConnectionManager, Depends(get_ws_manager)],
) -> None:
    """Subscribe a client to live Redis-backed standings and bracket updates for a tournament."""
    await _handle_room_ws(websocket, tournament_channel(tournament_id), ws_manager)
