from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.deps import get_ws_manager
from app.core.ws_manager import ConnectionManager

router = APIRouter(tags=["WebSockets"])


@router.websocket("/ws/matches/{match_id}")
async def match_telemetry_ws(
    websocket: WebSocket,
    match_id: UUID,
    ws_manager: Annotated[ConnectionManager, Depends(get_ws_manager)],
) -> None:
    """Subscribe a client to live Redis-backed telemetry updates for a match."""
    room_key = str(match_id)
    await ws_manager.connect(room_key, websocket)
    try:
        while True:
            # Keep the socket open and allow optional client ping/heartbeat frames.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        await ws_manager.disconnect(room_key, websocket)
