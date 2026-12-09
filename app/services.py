import re
import unicodedata
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AdminAction,
    Booking,
    BookingStatus,
    BookingStatusHistory,
    Business,
    BusinessStatus,
    Category,
    Notification,
    PriceType,
    Role,
    Service,
    Subcategory,
    User,
)


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", normalized)).strip("-")


async def unique_business_slug(db: AsyncSession, name: str) -> str:
    base = slugify(name) or "local-business"
    candidate = base
    for _ in range(10):
        exists = await db.scalar(select(Business.id).where(Business.slug == candidate))
        if not exists:
            return candidate
        candidate = f"{base}-{uuid.uuid4().hex[:8]}"
    raise HTTPException(status_code=409, detail="Could not create a unique business slug")


async def get_owned_business(db: AsyncSession, business_id: uuid.UUID, user: User) -> Business:
    business = await db.get(Business, business_id)
    if business is None or business.is_deleted:
        raise HTTPException(status_code=404, detail="Business not found")
    if business.owner_id != user.id and user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="You do not own this business")
    return business


async def get_owned_service(db: AsyncSession, service_id: uuid.UUID, user: User) -> tuple[Service, Business]:
    result = await db.execute(
        select(Service, Business)
        .join(Business, Business.id == Service.business_id)
        .where(Service.id == service_id, Service.is_deleted.is_(False))
    )
    row = result.first()
    if row is None:
        raise HTTPException(status_code=404, detail="Service not found")
    service, business = row
    if business.owner_id != user.id and user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="You do not own this service")
    return service, business


async def validate_service_categories(
    db: AsyncSession, category_id: uuid.UUID, subcategory_id: uuid.UUID
) -> None:
    subcategory = await db.get(Subcategory, subcategory_id)
    if subcategory is None or not subcategory.is_active:
        raise HTTPException(status_code=422, detail="Subcategory is unavailable")
    category = await db.get(Category, subcategory.category_id)
    if category_id != subcategory.category_id:
        raise HTTPException(status_code=422, detail="Subcategory does not belong to this category")
    if category is None:
        raise HTTPException(status_code=422, detail="Category is unavailable")


async def create_notification(
    db: AsyncSession, user_id: uuid.UUID, kind: str, title: str, body: str, payload: dict | None = None
) -> Notification:
    notification = Notification(user_id=user_id, kind=kind, title=title, body=body, payload=payload)
    db.add(notification)
    await db.flush()
    return notification


async def record_admin_action(
    db: AsyncSession, admin_id: uuid.UUID, action: str, target_type: str, target_id: uuid.UUID, details: dict | None = None
) -> None:
    db.add(
        AdminAction(
            admin_id=admin_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details=details,
        )
    )


BOOKING_TRANSITIONS: dict[BookingStatus, set[BookingStatus]] = {
    BookingStatus.PENDING: {BookingStatus.ACCEPTED, BookingStatus.REJECTED, BookingStatus.CANCELLED},
    BookingStatus.ACCEPTED: {BookingStatus.IN_PROGRESS, BookingStatus.CANCELLED},
    BookingStatus.IN_PROGRESS: {BookingStatus.COMPLETED},
    BookingStatus.REJECTED: set(),
    BookingStatus.CANCELLED: set(),
    BookingStatus.COMPLETED: set(),
}


async def transition_booking(
    db: AsyncSession,
    booking: Booking,
    actor: User,
    new_status: BookingStatus,
    note: str | None = None,
) -> Booking:
    if new_status not in BOOKING_TRANSITIONS[booking.status]:
        raise HTTPException(
            status_code=409,
            detail=f"Booking cannot transition from {booking.status.value} to {new_status.value}",
        )
    old_status = booking.status
    booking.status = new_status
    db.add(
        BookingStatusHistory(
            booking_id=booking.id,
            changed_by=actor.id,
            old_status=old_status,
            new_status=new_status,
            note=note,
        )
    )
    await db.flush()
    return booking


def displayed_price(price_type: PriceType, amount: Decimal | None) -> str:
    if amount is None or price_type == PriceType.QUOTE:
        return "Contact for price"
    if price_type == PriceType.STARTING:
        return f"Starting from ₹{amount}"
    if price_type == PriceType.HOURLY:
        return f"₹{amount} per hour"
    if price_type == PriceType.PER_VISIT:
        return f"₹{amount} per visit"
    if price_type == PriceType.PER_UNIT:
        return f"₹{amount} per unit"
    return f"₹{amount}"


async def current_utc() -> datetime:
    return datetime.now(timezone.utc)
