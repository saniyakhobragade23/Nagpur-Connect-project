import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db, get_session_factory
from app.models import Business, BusinessStatus, Conversation, Message, Role, User
from app.realtime import hub
from app.schemas import ConversationCreate, MessageCreate
from app.security import get_current_user, verify_access_token
from app.services import create_notification
from app.storage import validate_public_storage_urls

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/messages", tags=["messages"])


async def get_conversation(db: AsyncSession, conversation_id: uuid.UUID, user: User) -> Conversation:
    result = await db.execute(
        select(Conversation, Business)
        .join(Business, Business.id == Conversation.business_id)
        .where(Conversation.id == conversation_id)
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    conversation, business = row
    if user.role != Role.ADMIN and user.id not in {conversation.customer_id, business.owner_id}:
        raise HTTPException(status_code=403, detail="You are not a participant in this conversation")
    return conversation


@router.post("/conversations", status_code=status.HTTP_201_CREATED)
async def start_conversation(
    payload: ConversationCreate,
    customer: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    business = await db.get(Business, payload.business_id)
    if customer.role != Role.CUSTOMER:
        raise HTTPException(status_code=403, detail="Only customers can start a conversation")
    if business is None or business.status != BusinessStatus.APPROVED:
        raise HTTPException(status_code=404, detail="Business not found")
    conversation = await db.scalar(
        select(Conversation).where(
            Conversation.customer_id == customer.id, Conversation.business_id == business.id
        )
    )
    if conversation is None:
        conversation = Conversation(customer_id=customer.id, business_id=business.id)
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)
    return {"id": conversation.id, "business_id": conversation.business_id}


@router.get("/conversations")
async def list_conversations(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    query = select(Conversation, Business).join(Business, Business.id == Conversation.business_id)
    if user.role == Role.CUSTOMER:
        query = query.where(Conversation.customer_id == user.id)
    elif user.role == Role.OWNER:
        query = query.where(Business.owner_id == user.id)
    rows = (await db.execute(query.order_by(Conversation.updated_at.desc()))).all()
    return [
        {
            "id": conversation.id,
            "business_id": conversation.business_id,
            "business_name": business.name,
            "customer_id": conversation.customer_id,
            "updated_at": conversation.updated_at,
        }
        for conversation, business in rows
    ]


@router.get("/{conversation_id}")
async def list_messages(
    conversation_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    await get_conversation(db, conversation_id, user)
    rows = (
        await db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
            .limit(500)
        )
    ).all()
    return [
        {"id": item.id, "sender_id": item.sender_id, "body": item.body, "attachment_urls": item.attachment_urls or [], "created_at": item.created_at}
        for item in rows
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def send_message(
    payload: MessageCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    conversation = await get_conversation(db, payload.conversation_id, user)
    validate_public_storage_urls(payload.attachment_urls)
    message = Message(conversation_id=conversation.id, sender_id=user.id, body=payload.body, attachment_urls=payload.attachment_urls)
    db.add(message)
    business = await db.get(Business, conversation.business_id)
    recipient_id = business.owner_id if user.id == conversation.customer_id else conversation.customer_id
    notification = await create_notification(
        db, recipient_id, "message.new", "New message", "You have a new marketplace message.",
        {"conversation_id": str(conversation.id), "message_id": str(message.id)},
    )
    await db.commit()
    await db.refresh(message)
    event = {
        "type": "message.new",
        "conversation_id": str(conversation.id),
        "message_id": str(message.id),
        "sender_id": str(user.id),
        "body": message.body,
        "notification_id": str(notification.id),
    }
    await hub.publish(recipient_id, event)
    await hub.publish(user.id, event)
    return {"id": message.id, "conversation_id": conversation.id, "sender_id": user.id, "body": message.body, "created_at": message.created_at}


@router.websocket("/ws/{conversation_id}")
async def conversation_socket(websocket: WebSocket, conversation_id: uuid.UUID) -> None:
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
        result = await db.execute(
            select(Conversation, Business)
            .join(Business, Business.id == Conversation.business_id)
            .where(Conversation.id == conversation_id)
        )
        row = result.first()
        if user is None or user.status.value != "active" or row is None:
            await websocket.close(code=1008, reason="Conversation is unavailable")
            return
        conversation, business = row
        if user.id not in {conversation.customer_id, business.owner_id}:
            await websocket.close(code=1008, reason="Not a conversation participant")
            return
    await hub.connect(identity.user_id, websocket)
    subscription = await hub.subscribe_redis(identity.user_id)

    async def receive_messages() -> None:
        while True:
            raw = await websocket.receive_text()
            if len(raw) > 10_000:
                await websocket.send_json({"type": "error", "detail": "Message payload too large"})
                continue
            try:
                data = json.loads(raw)
                payload = MessageCreate(conversation_id=conversation_id, **data)
                validate_public_storage_urls(payload.attachment_urls)
            except (ValueError, TypeError, HTTPException):
                await websocket.send_json({"type": "error", "detail": "Invalid message payload"})
                continue
            async with factory() as session:
                message = Message(
                    conversation_id=conversation_id,
                    sender_id=identity.user_id,
                    body=payload.body,
                    attachment_urls=payload.attachment_urls,
                )
                session.add(message)
                conversation = await session.get(Conversation, conversation_id)
                business = await session.get(Business, conversation.business_id)
                recipient_id = business.owner_id if identity.user_id == conversation.customer_id else conversation.customer_id
                notification = await create_notification(
                    session, recipient_id, "message.new", "New message", "You have a new marketplace message.",
                    {"conversation_id": str(conversation_id), "message_id": str(message.id)},
                )
                await session.commit()
                await session.refresh(message)
            event = {
                "type": "message.new",
                "conversation_id": str(conversation_id),
                "message_id": str(message.id),
                "sender_id": str(identity.user_id),
                "body": message.body,
                "notification_id": str(notification.id),
            }
            await hub.publish(recipient_id, event)
            await hub.publish(identity.user_id, event)

    async def receive_pubsub() -> None:
        if subscription is None:
            await websocket.receive_text()
            return
        _, pubsub = subscription
        await hub.listen_redis(pubsub, websocket)

    try:
        tasks = [asyncio.create_task(receive_messages())]
        if subscription is not None:
            tasks.append(asyncio.create_task(receive_pubsub()))
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            exception = task.exception()
            if exception and not isinstance(exception, WebSocketDisconnect):
                raise exception
    except WebSocketDisconnect:
        pass
    finally:
        await hub.disconnect(identity.user_id, websocket)
        if subscription is not None:
            _, pubsub = subscription
            await pubsub.unsubscribe(f"user:{identity.user_id}")
            await pubsub.aclose()
