import asyncio
import json
import logging
from collections import defaultdict
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.cache import get_redis

logger = logging.getLogger(__name__)


class RealtimeHub:
    def __init__(self) -> None:
        self._connections: dict[UUID, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, user_id: UUID, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[user_id].add(websocket)

    async def disconnect(self, user_id: UUID, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections[user_id].discard(websocket)
            if not self._connections[user_id]:
                self._connections.pop(user_id, None)

    async def publish(self, user_id: UUID, event: dict) -> None:
        client = await get_redis()
        if client is not None:
            try:
                await client.publish(f"user:{user_id}", json.dumps(event, default=str))
            except RedisError:
                logger.warning("Redis realtime publish failed")
            return
        async with self._lock:
            connections = tuple(self._connections.get(user_id, ()))
        for connection in connections:
            try:
                await connection.send_json(event)
            except (RuntimeError, WebSocketDisconnect):
                await self.disconnect(user_id, connection)

    async def subscribe_redis(self, user_id: UUID) -> tuple[Redis, object] | None:
        client = await get_redis()
        if client is None:
            return None
        try:
            pubsub = client.pubsub()
            await pubsub.subscribe(f"user:{user_id}")
        except RedisError:
            logger.warning("Redis realtime subscription unavailable")
            return None
        return client, pubsub

    async def listen_redis(self, pubsub: object, websocket: WebSocket) -> None:
        async for message in pubsub.listen():  # type: ignore[attr-defined]
            if message.get("type") == "message":
                await websocket.send_text(message["data"])


hub = RealtimeHub()
