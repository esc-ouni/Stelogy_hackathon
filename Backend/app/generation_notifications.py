import asyncio
from collections import defaultdict

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from app.database import SessionLocal
from app.roles import roles_for
from app.security import CLERK_AUTHORIZED_PARTIES, get_clerk_hr_user


router = APIRouter(prefix="/api")
connections: dict[str, set[WebSocket]] = defaultdict(set)


def disconnect(owner_id: str, socket: WebSocket) -> None:
    sockets = connections.get(owner_id)
    if sockets is not None:
        sockets.discard(socket)
        if not sockets:
            connections.pop(owner_id, None)


async def notify_generation_complete(owner_id: str, job_id: str, forms: list[dict[str, str]]) -> None:
    payload = {"type": "generation_completed", "job_id": job_id, "forms": forms}

    async def send(socket: WebSocket) -> None:
        try:
            async with asyncio.timeout(2):
                await socket.send_json(payload)
        except (WebSocketDisconnect, RuntimeError, OSError, TimeoutError):
            disconnect(owner_id, socket)

    await asyncio.gather(*(send(socket) for socket in tuple(connections.get(owner_id, ()))))


@router.websocket("/ws/form-generation")
async def generation_notifications(socket: WebSocket) -> None:
    if socket.headers.get("origin") not in CLERK_AUTHORIZED_PARTIES:
        await socket.close(code=1008)
        return
    await socket.accept()
    try:
        # Keep session tokens out of the request URL and proxy logs.
        async with asyncio.timeout(10):
            message = await socket.receive()
        if message["type"] == "websocket.disconnect":
            return
        token = message.get("text")
        if not token:
            await socket.close(code=4401)
            return
        async with SessionLocal() as db:
            user = await get_clerk_hr_user(token, db)
            if "template_admin" not in roles_for(user):
                await socket.close(code=4403)
                return
            owner_id = user.id
    except WebSocketDisconnect:
        return
    except TimeoutError:
        await socket.close(code=4401)
        return
    except HTTPException as error:
        await socket.close(code=4401 if error.status_code < 500 else 1011)
        return

    connections[owner_id].add(socket)
    try:
        while (await socket.receive())["type"] != "websocket.disconnect":
            continue
    finally:
        disconnect(owner_id, socket)
