import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Booking, BookingStatus, Business, Review, Role, Service, User
from app.schemas import ReviewCreate, ReviewResponse
from app.security import get_current_user, require_roles

router = APIRouter(prefix="/reviews", tags=["reviews"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_review(
    payload: ReviewCreate,
    customer: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    booking = await db.get(Booking, payload.booking_id)
    if booking is None:
        raise HTTPException(status_code=404, detail="Booking not found")
    if booking.customer_id != customer.id:
        raise HTTPException(status_code=403, detail="You may review only your own bookings")
    if booking.status != BookingStatus.COMPLETED:
        raise HTTPException(status_code=409, detail="A review can be submitted after service completion")
    review = Review(
        booking_id=booking.id,
        customer_id=customer.id,
        business_id=booking.business_id,
        service_id=booking.service_id,
        rating=payload.rating,
        comment=payload.comment,
    )
    db.add(review)
    await db.commit()
    await db.refresh(review)
    return {"id": review.id, "rating": review.rating, "comment": review.comment, "created_at": review.created_at}


@router.get("")
async def list_my_reviews(
    page: int = 1,
    limit: int = 20,
    user: User = Depends(require_roles(Role.CUSTOMER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if page < 1 or limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="Invalid pagination")
    query = select(Review).where(Review.customer_id == user.id)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    reviews = (
        await db.scalars(query.order_by(Review.created_at.desc()).offset((page - 1) * limit).limit(limit))
    ).all()
    return {
        "items": [
            {"id": item.id, "booking_id": item.booking_id, "service_id": item.service_id,
             "business_id": item.business_id, "rating": item.rating, "comment": item.comment,
             "owner_response": item.owner_response, "created_at": item.created_at}
            for item in reviews
        ],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


@router.get("/businesses/{business_id}")
async def list_business_reviews(business_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> list[dict]:
    if await db.get(Business, business_id) is None:
        raise HTTPException(status_code=404, detail="Business not found")
    reviews = (
        await db.scalars(
            select(Review)
            .where(Review.business_id == business_id, Review.is_hidden.is_(False))
            .order_by(Review.created_at.desc())
        )
    ).all()
    return [
        {
            "id": review.id,
            "service_id": review.service_id,
            "rating": review.rating,
            "comment": review.comment,
            "owner_response": review.owner_response,
            "created_at": review.created_at,
        }
        for review in reviews
    ]


@router.patch("/{review_id}/response")
async def respond_to_review(
    review_id: uuid.UUID,
    payload: ReviewResponse,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    review = await db.get(Review, review_id)
    if review is None:
        raise HTTPException(status_code=404, detail="Review not found")
    business = await db.get(Business, review.business_id)
    if business.owner_id != owner.id:
        raise HTTPException(status_code=403, detail="You do not own this business")
    review.owner_response = payload.response.strip()
    await db.commit()
    return {"review_id": review_id, "owner_response": review.owner_response}
