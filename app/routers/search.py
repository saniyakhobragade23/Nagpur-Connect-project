import hashlib
import json
import math
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.cache import cache_get, cache_set
from app.db import get_db
from app.models import (
    Business,
    BusinessHour,
    BusinessStatus,
    Category,
    Review,
    Service,
    ServiceArea,
    SearchEvent,
    Subcategory,
)

router = APIRouter(prefix="/search", tags=["search"])


def _service_result(row) -> dict:
    service, business, category, subcategory, rating = row
    amount = service.starting_price
    if amount is None or service.price_type.value == "quote":
        display_price = "Contact for price"
    elif service.price_type.value == "starting":
        display_price = f"Starting from ₹{amount}"
    elif service.price_type.value == "hourly":
        display_price = f"₹{amount} per hour"
    elif service.price_type.value == "per_visit":
        display_price = f"₹{amount} per visit"
    elif service.price_type.value == "per_unit":
        display_price = f"₹{amount} per unit"
    else:
        display_price = f"₹{amount}"
    return {
        "id": service.id,
        "name": service.name,
        "description": service.description,
        "category": {"id": category.id, "name": category.name},
        "subcategory": {"id": subcategory.id, "name": subcategory.name},
        "business": {
            "id": business.id,
            "name": business.name,
            "slug": business.slug,
            "verified": business.verified_at is not None,
            "locality": business.locality,
            "pincode": business.pincode,
            "city": business.city,
            "latitude": business.latitude,
            "longitude": business.longitude,
        },
        "price_type": service.price_type.value,
        "starting_price": amount,
        "maximum_price": service.maximum_price,
        "currency": service.currency,
        "unit": service.unit,
        "display_price": display_price,
        "rating": float(rating) if rating is not None else None,
    }


def _query(params: dict, now: datetime):
    rating_query = (
        select(func.avg(Review.rating))
        .where(Review.service_id == Service.id, Review.is_hidden.is_(False))
        .correlate(Service)
        .scalar_subquery()
    )
    statement = (
        select(Service, Business, Category, Subcategory, rating_query.label("average_rating"))
        .join(Business, Business.id == Service.business_id)
        .join(Category, Category.id == Service.category_id)
        .join(Subcategory, Subcategory.id == Service.subcategory_id)
        .where(
            Service.is_active.is_(True),
            Service.is_deleted.is_(False),
            Business.status == BusinessStatus.APPROVED,
            Business.is_deleted.is_(False),
            Category.is_active.is_(True),
            Subcategory.is_active.is_(True),
        )
    )
    count_query = (
        select(func.count(Service.id))
        .join(Business, Business.id == Service.business_id)
        .join(Category, Category.id == Service.category_id)
        .join(Subcategory, Subcategory.id == Service.subcategory_id)
        .where(*statement._where_criteria)
    )
    if params["q"]:
        search_text = func.coalesce(Service.name, "") + " " + func.coalesce(Service.description, "")
        provider_text = func.concat(Business.name, " ", Business.locality)
        ts_query = func.plainto_tsquery("simple", params["q"])
        statement = statement.where(
            or_(
                func.to_tsvector("simple", search_text).op("@@")(ts_query),
                func.similarity(Service.name, params["q"]) > 0.12,
                func.similarity(provider_text, params["q"]) > 0.12,
            )
        )
        count_query = count_query.where(
            or_(
                func.to_tsvector("simple", search_text).op("@@")(ts_query),
                func.similarity(Service.name, params["q"]) > 0.12,
                func.similarity(provider_text, params["q"]) > 0.12,
            )
        )
        relevance = func.ts_rank_cd(func.to_tsvector("simple", search_text), ts_query)
        statement = statement.order_by(
            relevance.desc(), func.similarity(Service.name, params["q"]).desc(), func.similarity(Business.name, params["q"]).desc()
        )
    if params.get("business_id"):
        statement = statement.where(Business.id == params["business_id"])
        count_query = count_query.where(Business.id == params["business_id"])
    if params["category_id"]:
        statement = statement.where(Service.category_id == params["category_id"])
        count_query = count_query.where(Service.category_id == params["category_id"])
    if params["subcategory_id"]:
        statement = statement.where(Service.subcategory_id == params["subcategory_id"])
        count_query = count_query.where(Service.subcategory_id == params["subcategory_id"])
    if params["locality"]:
        locality_match = or_(
            func.lower(Business.locality) == params["locality"].lower(),
            select(ServiceArea.id)
            .where(
                ServiceArea.business_id == Business.id,
                func.lower(ServiceArea.locality) == params["locality"].lower(),
            )
            .exists(),
        )
        statement = statement.where(locality_match)
        count_query = count_query.where(locality_match)
    if params["pincode"]:
        pincode_match = or_(
            Business.pincode == params["pincode"],
            select(ServiceArea.id)
            .where(ServiceArea.business_id == Business.id, ServiceArea.pincode == params["pincode"])
            .exists(),
        )
        statement = statement.where(pincode_match)
        count_query = count_query.where(pincode_match)
    if params["min_price"] is not None:
        statement = statement.where(Service.starting_price >= params["min_price"])
        count_query = count_query.where(Service.starting_price >= params["min_price"])
    if params["max_price"] is not None:
        statement = statement.where(Service.starting_price <= params["max_price"])
        count_query = count_query.where(Service.starting_price <= params["max_price"])
    if params["min_rating"] is not None:
        statement = statement.where(rating_query >= params["min_rating"])
        count_query = count_query.where(rating_query >= params["min_rating"])
    if params["verified_only"]:
        statement = statement.where(Business.verified_at.is_not(None))
        count_query = count_query.where(Business.verified_at.is_not(None))
    if params["available_only"]:
        weekday = now.weekday()
        current_time = now.strftime("%H:%M")
        is_open = (
            select(BusinessHour.id)
            .where(
                BusinessHour.business_id == Business.id,
                BusinessHour.weekday == weekday,
                BusinessHour.is_closed.is_(False),
                BusinessHour.opens_at <= current_time,
                BusinessHour.closes_at > current_time,
            )
            .exists()
        )
        statement = statement.where(is_open)
        count_query = count_query.where(is_open)
    return statement, count_query


@router.get("")
async def search_services(
    q: str | None = Query(default=None, max_length=120),
    business_id: UUID | None = None,
    category_id: UUID | None = None,
    subcategory_id: UUID | None = None,
    locality: str | None = Query(default=None, max_length=120),
    pincode: str | None = Query(default=None, pattern=r"^\d{6}$"),
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    min_rating: float | None = Query(default=None, ge=1, le=5),
    verified_only: bool = False,
    available_only: bool = False,
    sort: Literal["relevance", "price_asc", "price_desc", "rating", "nearest"] = "relevance",
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(status_code=422, detail="min_price cannot exceed max_price")
    if sort == "nearest" and (latitude is None or longitude is None):
        raise HTTPException(status_code=422, detail="latitude and longitude are required for nearest sorting")
    filters = {
        "q": q.strip() if q else "",
        "business_id": str(business_id) if business_id else None,
        "category_id": str(category_id) if category_id else None,
        "subcategory_id": str(subcategory_id) if subcategory_id else None,
        "locality": locality.strip() if locality else None,
        "pincode": pincode,
        "min_price": str(min_price) if min_price is not None else None,
        "max_price": str(max_price) if max_price is not None else None,
        "min_rating": min_rating,
        "verified_only": verified_only,
        "available_only": available_only,
        "sort": sort,
        "latitude": latitude,
        "longitude": longitude,
        "page": page,
        "limit": limit,
    }
    key = "search:" + hashlib.sha256(json.dumps(filters, sort_keys=True).encode()).hexdigest()
    if q and q.strip():
        db.add(SearchEvent())
        await db.commit()
    cached = await cache_get(key)
    if cached is not None:
        return cached
    params = {**filters, "category_id": category_id, "subcategory_id": subcategory_id,
              "min_price": min_price, "max_price": max_price}
    statement, count_query = _query(params, datetime.now(ZoneInfo("Asia/Kolkata")))
    if sort == "price_asc":
        statement = statement.order_by(None).order_by(Service.starting_price.asc().nulls_last())
    elif sort == "price_desc":
        statement = statement.order_by(None).order_by(Service.starting_price.desc().nulls_last())
    elif sort == "rating":
        statement = statement.order_by(None).order_by(rating_order().desc().nulls_last())
    elif sort == "nearest":
        lat1 = func.radians(Business.latitude)
        lat2 = func.radians(latitude)
        delta_lon = func.radians(Business.longitude - longitude)
        cosine = func.cos(lat1) * func.cos(lat2) * func.cos(delta_lon) + func.sin(lat1) * func.sin(lat2)
        distance = func.acos(func.least(1.0, func.greatest(-1.0, cosine)))
        statement = statement.order_by(None).order_by(
            distance.asc().nulls_last()
        )
    elif sort == "relevance" and not params["q"]:
        statement = statement.order_by(Service.created_at.desc())
    total = await db.scalar(count_query) or 0
    rows = (
        await db.execute(statement.offset((page - 1) * limit).limit(limit))
    ).all()
    result = {
        "items": [_service_result(row) for row in rows],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": math.ceil(total / limit)},
    }
    await cache_set(key, result, ttl=45)
    return result


def rating_order():
    return (
        select(func.avg(Review.rating))
        .where(Review.service_id == Service.id, Review.is_hidden.is_(False))
        .correlate(Service)
        .scalar_subquery()
    )


@router.get("/suggestions")
async def search_suggestions(
    q: str = Query(min_length=2, max_length=80),
    limit: int = Query(default=8, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    matches = (
        await db.execute(
            select(Service.id, Service.name, Business.name, Category.name)
            .join(Business, Business.id == Service.business_id)
            .join(Category, Category.id == Service.category_id)
            .where(
                Service.is_active.is_(True),
                Business.status == BusinessStatus.APPROVED,
                or_(
                    func.to_tsvector("simple", func.coalesce(Service.name, "") + " " + func.coalesce(Service.description, "")).op("@@")(func.plainto_tsquery("simple", q)),
                    func.similarity(Service.name, q) > 0.12,
                    func.similarity(Business.name, q) > 0.12,
                ),
            )
            .order_by(func.similarity(Service.name, q).desc())
            .limit(limit)
        )
    ).all()
    return [
        {"service_id": service_id, "service": service_name, "business": business_name, "category": category_name}
        for service_id, service_name, business_name, category_name in matches
    ]
