import uuid

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    Business,
    BusinessStatus,
    Enquiry,
    EnquiryMessage,
    Notification,
    Role,
    Service,
    User,
)
from app.realtime import hub
from app.schemas import EnquiryCreate, EnquiryReply
from app.security import get_current_user, require_roles
from app.services import create_notification
from app.storage import upload_image, validate_public_storage_urls

router = APIRouter(prefix="/enquiries", tags=["enquiries"])


def enquiry_message_dict(message: EnquiryMessage) -> dict:
    return {
        "id": message.id,
        "enquiry_id": message.enquiry_id,
        "sender_id": message.sender_id,
        "body": message.body,
        "attachment_urls": message.attachment_urls or [],
        "created_at": message.created_at,
    }


def validate_attachment_urls(urls: list[str]) -> None:
    validate_public_storage_urls(urls)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_enquiry(
    payload: EnquiryCreate,
    customer: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    business = await db.get(Business, payload.business_id)
    if business is None or business.status != BusinessStatus.APPROVED or business.is_deleted:
        raise HTTPException(status_code=404, detail="Business not found")
    if payload.service_id is not None:
        service = await db.get(Service, payload.service_id)
        if service is None or service.business_id != business.id or not service.is_active:
            raise HTTPException(status_code=422, detail="Service does not belong to this business")
    validate_attachment_urls(payload.attachment_urls)
    enquiry = Enquiry(
        customer_id=customer.id,
        business_id=business.id,
        service_id=payload.service_id,
        preferred_at=payload.preferred_at,
    )
    db.add(enquiry)
    await db.flush()
    db.add(
        EnquiryMessage(
            enquiry_id=enquiry.id,
            sender_id=customer.id,
            body=payload.message,
            attachment_urls=payload.attachment_urls,
        )
    )
    notification = await create_notification(
        db,
        business.owner_id,
        "enquiry.created",
        "New customer enquiry",
        "A customer sent your business an enquiry.",
        {"enquiry_id": str(enquiry.id)},
    )
    await db.commit()
    await db.refresh(enquiry)
    await hub.publish(
        business.owner_id,
        {"type": "enquiry.created", "enquiry_id": str(enquiry.id), "notification_id": str(notification.id)},
    )
    return {"id": enquiry.id, "business_id": enquiry.business_id, "status": enquiry.status, "created_at": enquiry.created_at}


@router.get("")
async def list_enquiries(
    page: int = 1,
    limit: int = 20,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if page < 1 or limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="Invalid pagination")
    first_message = (
        select(EnquiryMessage.body)
        .where(EnquiryMessage.enquiry_id == Enquiry.id)
        .order_by(EnquiryMessage.created_at.asc())
        .limit(1)
        .scalar_subquery()
    )
    latest_message = (
        select(EnquiryMessage.body)
        .where(EnquiryMessage.enquiry_id == Enquiry.id)
        .order_by(EnquiryMessage.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )
    query = select(Enquiry, Business, Service, first_message, latest_message).join(Business, Business.id == Enquiry.business_id).outerjoin(Service, Service.id == Enquiry.service_id)
    if user.role == Role.CUSTOMER:
        query = query.where(Enquiry.customer_id == user.id)
    elif user.role == Role.OWNER:
        query = query.where(Business.owner_id == user.id)
    total = await db.scalar(select(func.count()).select_from(query.with_only_columns(Enquiry.id).order_by(None).subquery())) or 0
    rows = (await db.execute(query.order_by(Enquiry.created_at.desc()).offset((page - 1) * limit).limit(limit))).all()
    return {
      "items": [
        {
            "id": enquiry.id,
            "business_id": enquiry.business_id,
            "service_id": enquiry.service_id,
            "business_name": business.name,
            "service_name": service.name if service else None,
            "status": enquiry.status,
            "created_at": enquiry.created_at,
            "message": first_body,
            "latest_message": latest_body,
        }
        for enquiry, business, service, first_body, latest_body in rows
      ],
      "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


async def get_participant_enquiry(db: AsyncSession, enquiry_id: uuid.UUID, user: User) -> Enquiry:
    result = await db.execute(
        select(Enquiry, Business)
        .join(Business, Business.id == Enquiry.business_id)
        .where(Enquiry.id == enquiry_id)
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Enquiry not found")
    enquiry, business = row
    if user.role != Role.ADMIN and user.id not in {enquiry.customer_id, business.owner_id}:
        raise HTTPException(status_code=403, detail="You are not a participant in this enquiry")
    return enquiry


@router.get("/{enquiry_id}/messages")
async def list_enquiry_messages(
    enquiry_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    await get_participant_enquiry(db, enquiry_id, user)
    messages = (
        await db.scalars(
            select(EnquiryMessage).where(EnquiryMessage.enquiry_id == enquiry_id).order_by(EnquiryMessage.created_at)
        )
    ).all()
    return [enquiry_message_dict(message) for message in messages]


@router.post("/{enquiry_id}/messages", status_code=status.HTTP_201_CREATED)
async def reply_to_enquiry(
    enquiry_id: uuid.UUID,
    payload: EnquiryReply,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    enquiry = await get_participant_enquiry(db, enquiry_id, user)
    validate_attachment_urls(payload.attachment_urls)
    message = EnquiryMessage(
        enquiry_id=enquiry_id,
        sender_id=user.id,
        body=payload.message,
        attachment_urls=payload.attachment_urls,
    )
    db.add(message)
    enquiry.status = "replied"
    recipient_id = enquiry.customer_id if user.id != enquiry.customer_id else (
        await db.get(Business, enquiry.business_id)
    ).owner_id
    notification = await create_notification(
        db,
        recipient_id,
        "enquiry.reply",
        "New enquiry message",
        "You have a new message about a service enquiry.",
        {"enquiry_id": str(enquiry_id)},
    )
    await db.commit()
    await db.refresh(message)
    await hub.publish(
        recipient_id,
        {"type": "enquiry.reply", "enquiry_id": str(enquiry_id), "notification_id": str(notification.id)},
    )
    return enquiry_message_dict(message)


@router.post("/{enquiry_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_enquiry_attachment(
    enquiry_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_participant_enquiry(db, enquiry_id, user)
    path, url = await upload_image(file, f"enquiries/{enquiry_id}/{user.id}")
    return {"path": path, "url": url}
