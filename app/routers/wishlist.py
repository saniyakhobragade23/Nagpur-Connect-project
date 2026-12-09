import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Business, BusinessStatus, Service, Wishlist, User
from app.security import require_roles
from app.models import Role

router = APIRouter(prefix="/wishlist", tags=["wishlist"])


@router.get("")
async def list_wishlist(
    user: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    rows = (
        await db.execute(
            select(Wishlist, Service, Business)
            .join(Service, Service.id == Wishlist.service_id)
            .join(Business, Business.id == Service.business_id)
            .where(Wishlist.user_id == user.id, Service.is_deleted.is_(False))
            .order_by(Wishlist.created_at.desc())
        )
    ).all()
    return [
        {
            "id": item.id,
            "service": {"id": service.id, "name": service.name, "price": service.starting_price, "price_type": service.price_type.value},
            "business": {"id": business.id, "name": business.name, "locality": business.locality, "verified": business.verified_at is not None},
            "created_at": item.created_at,
        }
        for item, service, business in rows
    ]


@router.put("/{service_id}", status_code=status.HTTP_201_CREATED)
async def add_to_wishlist(
    service_id: uuid.UUID,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service = await db.scalar(
        select(Service)
        .join(Business, Business.id == Service.business_id)
        .where(
            Service.id == service_id,
            Service.is_active.is_(True),
            Service.is_deleted.is_(False),
            Business.status == BusinessStatus.APPROVED,
        )
    )
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    item = await db.scalar(select(Wishlist).where(Wishlist.user_id == user.id, Wishlist.service_id == service_id))
    if item is None:
        item = Wishlist(user_id=user.id, service_id=service_id)
        db.add(item)
        await db.commit()
    return {"service_id": service_id, "saved": True}


@router.delete("/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_from_wishlist(
    service_id: uuid.UUID,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db),
) -> Response:
    item = await db.scalar(select(Wishlist).where(Wishlist.user_id == user.id, Wishlist.service_id == service_id))
    if item is not None:
        await db.delete(item)
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
