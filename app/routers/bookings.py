import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    Booking,
    BookingStatus,
    BookingStatusHistory,
    Business,
    BusinessStatus,
    Notification,
    Role,
    Service,
    User,
)
from app.realtime import hub
from app.schemas import BookingCreate, BookingStatusUpdate
from app.security import get_current_user, require_roles
from app.services import create_notification, transition_booking

router = APIRouter(prefix="/bookings", tags=["bookings"])


def booking_dict(booking: Booking) -> dict:
    return {
        "id": booking.id,
        "customer_id": booking.customer_id,
        "business_id": booking.business_id,
        "service_id": booking.service_id,
        "preferred_at": booking.preferred_at,
        "status": booking.status.value,
        "customer_name": booking.customer_name,
        "customer_phone": booking.customer_phone,
        "locality": booking.locality,
        "pincode": booking.pincode,
        "private_address": booking.private_address,
        "customer_note": booking.customer_note,
        "quoted_price": booking.quoted_price,
        "created_at": booking.created_at,
        "updated_at": booking.updated_at,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_booking(
    payload: BookingCreate,
    customer: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    result = await db.execute(
        select(Service, Business)
        .join(Business, Business.id == Service.business_id)
        .where(
            Service.id == payload.service_id,
            Service.is_active.is_(True),
            Service.is_deleted.is_(False),
            Business.status == BusinessStatus.APPROVED,
            Business.is_deleted.is_(False),
        )
    )
    pair = result.first()
    if pair is None:
        raise HTTPException(status_code=404, detail="Service is not available for booking")
    _, business = pair
    booking = Booking(
        customer_id=customer.id,
        business_id=business.id,
        status=BookingStatus.PENDING,
        **payload.model_dump(),
    )
    db.add(booking)
    await db.flush()
    db.add(
        BookingStatusHistory(
            booking_id=booking.id,
            changed_by=customer.id,
            old_status=None,
            new_status=BookingStatus.PENDING,
            note="Booking request created",
        )
    )
    db.add(
        Notification(
            user_id=business.owner_id,
            kind="booking.created",
            title="New booking request",
            body=f"{payload.customer_name} requested a service appointment.",
            payload={"booking_id": str(booking.id), "service_id": str(payload.service_id)},
        )
    )
    await db.commit()
    await db.refresh(booking)
    event = {"type": "booking.created", "booking_id": str(booking.id), "status": booking.status.value}
    await hub.publish(business.owner_id, event)
    return booking_dict(booking)


@router.get("")
async def list_bookings(
    status_filter: BookingStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    query = select(Booking)
    if user.role == Role.CUSTOMER:
        query = query.where(Booking.customer_id == user.id)
    elif user.role == Role.OWNER:
        query = query.join(Business, Business.id == Booking.business_id).where(Business.owner_id == user.id)
    if status_filter is not None:
        query = query.where(Booking.status == status_filter)
    total = await db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = (await db.scalars(query.order_by(Booking.created_at.desc()).offset((page - 1) * limit).limit(limit))).all()
    return {
        "items": [booking_dict(row) for row in rows],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


@router.get("/{booking_id}")
async def booking_details(
    booking_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    booking = await db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    business = await db.get(Business, booking.business_id)
    if user.id not in {booking.customer_id, business.owner_id} and user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="You are not a participant in this booking")
    return booking_dict(booking)


@router.get("/{booking_id}/history")
async def booking_history(
    booking_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    booking = await db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    business = await db.get(Business, booking.business_id)
    if user.id not in {booking.customer_id, business.owner_id} and user.role != Role.ADMIN:
        raise HTTPException(status_code=403, detail="You are not a participant in this booking")
    history = (
        await db.scalars(
            select(BookingStatusHistory)
            .where(BookingStatusHistory.booking_id == booking_id)
            .order_by(BookingStatusHistory.created_at)
        )
    ).all()
    return [
        {
            "old_status": item.old_status.value if item.old_status else None,
            "new_status": item.new_status.value,
            "note": item.note,
            "changed_at": item.created_at,
        }
        for item in history
    ]


@router.patch("/{booking_id}/status")
async def update_booking_status(
    booking_id: uuid.UUID,
    payload: BookingStatusUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    booking = await db.scalar(select(Booking).where(Booking.id == booking_id).with_for_update())
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    business = await db.get(Business, booking.business_id)
    target_status = BookingStatus(payload.status)
    if user.role == Role.CUSTOMER:
        if booking.customer_id != user.id or target_status != BookingStatus.CANCELLED:
            raise HTTPException(status_code=403, detail="Customers may only cancel their own bookings")
        recipient = business.owner_id
    elif user.role == Role.OWNER:
        if business.owner_id != user.id:
            raise HTTPException(status_code=403, detail="You do not own this booking")
        recipient = booking.customer_id
    else:
        raise HTTPException(status_code=403, detail="Administrators cannot update booking status")
    await transition_booking(db, booking, user, target_status, payload.note)
    notification = await create_notification(
        db,
        recipient,
        "booking.status",
        "Booking status updated",
        f"Your booking is now {target_status.value.replace('_', ' ')}.",
        {"booking_id": str(booking.id), "status": target_status.value},
    )
    await db.commit()
    await db.refresh(booking)
    await hub.publish(recipient, {"type": "booking.status", "booking_id": str(booking.id), "status": target_status.value, "notification_id": str(notification.id)})
    await hub.publish(user.id, {"type": "booking.status", "booking_id": str(booking.id), "status": target_status.value})
    return booking_dict(booking)
