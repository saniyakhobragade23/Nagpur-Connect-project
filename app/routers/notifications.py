import asyncio
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db, get_session_factory
from app.models import Notification, User
from app.realtime import hub
from app.security import get_current_user, verify_access_token

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
async def list_notifications(
    unread_only: bool = False,
    limit: int = 50,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    if not 1 <= limit <= 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100")
    query = select(Notification).where(Notification.user_id == user.id)
    if unread_only:
        query = query.where(Notification.read_at.is_(None))
    rows = (await db.scalars(query.order_by(Notification.created_at.desc()).limit(limit))).all()
    return [
        {
            "id": item.id,
            "kind": item.kind,
            "title": item.title,
            "body": item.body,
            "payload": item.payload,
            "read_at": item.read_at,
            "created_at": item.created_at,
        }
        for item in rows
    ]


@router.patch("/{notification_id}/read")
async def mark_notification_read(
    notification_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    notification = await db.get(Notification, notification_id)
    if notification is None or notification.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    notification.read_at = datetime.now(timezone.utc)
    await db.commit()
    return {"id": notification.id, "read_at": notification.read_at}


@router.websocket("/ws")
async def notifications_socket(websocket: WebSocket) -> None:
    token = websocket.query_params.get("access_token")
    if not token:
        await websocket.close(code=1008, reason="Authentication required")
        return
    try:
        identity = await verify_access_token(token)
        factory = get_session_factory()
    except HTTPException:
        await websocket.close(code=1008, reason="Invalid authentication")
        return

    async with factory() as db:
        user = await db.get(User, identity.user_id)
        if user is None or user.status.value != "active":
            await websocket.close(code=1008, reason="Account is unavailable")
            return

    await hub.connect(identity.user_id, websocket)
    subscription = await hub.subscribe_redis(identity.user_id)

    async def wait_for_disconnect() -> None:
        while True:
            await websocket.receive_text()

    tasks = [asyncio.create_task(wait_for_disconnect())]
    if subscription is not None:
        _, pubsub = subscription
        tasks.append(asyncio.create_task(hub.listen_redis(pubsub, websocket)))
    try:
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if subscription is not None:
            _, pubsub = subscription
            await pubsub.unsubscribe(f"user:{identity.user_id}")
            await pubsub.aclose()
        await hub.disconnect(identity.user_id, websocket)
