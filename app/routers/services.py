import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    Booking,
    BookingStatus,
    Business,
    BusinessStatus,
    Category,
    Enquiry,
    PriceType,
    Review,
    Role,
    Service,
    ServiceImage,
    ServicePricing,
    Subcategory,
    User,
)
from app.schemas import ServiceCreate, ServicePricingCreate, ServiceRead
from app.realtime import hub
from app.security import get_current_user, require_roles
from app.services import get_owned_business, get_owned_service, validate_service_categories
from app.storage import upload_image

router = APIRouter(tags=["services"])


def parse_price_type(value: str) -> PriceType:
    try:
        return PriceType(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Unsupported price type") from exc


@router.post("/businesses/{business_id}/services", response_model=ServiceRead, status_code=status.HTTP_201_CREATED)
async def create_service(
    business_id: uuid.UUID,
    payload: ServiceCreate,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> Service:
    business = await get_owned_business(db, business_id, owner)
    await validate_service_categories(db, payload.category_id, payload.subcategory_id)
    values = payload.model_dump()
    values["price_type"] = parse_price_type(values["price_type"])
    service = Service(business_id=business.id, **values)
    db.add(service)
    await db.commit()
    await db.refresh(service)
    await hub.publish(
        owner.id,
        {"type": "business.availability", "business_id": str(business.id), "service_id": str(service.id)},
    )
    return service


@router.get("/businesses/{business_id}/services", response_model=list[ServiceRead])
async def list_business_services(business_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> list[Service]:
    business = await db.get(Business, business_id)
    if business is None or business.status != BusinessStatus.APPROVED or business.is_deleted:
        raise HTTPException(status_code=404, detail="Business not found")
    return list(
        (
            await db.scalars(
                select(Service).where(
                    Service.business_id == business_id,
                    Service.is_active.is_(True),
                    Service.is_deleted.is_(False),
                )
            )
        ).all()
    )


@router.get("/businesses/{business_id}/services/mine", response_model=list[ServiceRead])
async def list_my_business_services(
    business_id: uuid.UUID,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> list[Service]:
    await get_owned_business(db, business_id, owner)
    return list(
        (
            await db.scalars(
                select(Service).where(Service.business_id == business_id, Service.is_deleted.is_(False))
            )
        ).all()
    )


@router.get("/businesses/{business_id}/analytics")
async def business_analytics(
    business_id: uuid.UUID,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_owned_business(db, business_id, owner)
    return {
        "active_services": await db.scalar(
            select(func.count(Service.id)).where(
                Service.business_id == business_id,
                Service.is_active.is_(True),
                Service.is_deleted.is_(False),
            )
        ),
        "bookings": await db.scalar(
            select(func.count(Booking.id)).where(Booking.business_id == business_id)
        ),
        "pending_bookings": await db.scalar(
            select(func.count(Booking.id)).where(
                Booking.business_id == business_id,
                Booking.status == BookingStatus.PENDING,
            )
        ),
        "enquiries": await db.scalar(
            select(func.count(Enquiry.id)).where(Enquiry.business_id == business_id)
        ),
        "average_rating": await db.scalar(
            select(func.avg(Review.rating)).where(
                Review.business_id == business_id,
                Review.is_hidden.is_(False),
            )
        ),
    }


@router.get("/services/{service_id}")
async def service_details(service_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> dict:
    result = await db.execute(
        select(Service, Business)
        .join(Business, Business.id == Service.business_id)
        .where(
            Service.id == service_id,
            Service.is_active.is_(True),
            Service.is_deleted.is_(False),
            Business.status == BusinessStatus.APPROVED,
            Business.is_deleted.is_(False),
        )
    )
    pair = result.first()
    if pair is None:
        raise HTTPException(status_code=404, detail="Service not found")
    service, business = pair
    category = await db.get(Category, service.category_id)
    subcategory = await db.get(Subcategory, service.subcategory_id)
    return {
        "id": service.id,
        "business_id": service.business_id,
        "category_id": service.category_id,
        "subcategory_id": service.subcategory_id,
        "name": service.name,
        "description": service.description,
        "price_type": service.price_type.value,
        "starting_price": service.starting_price,
        "maximum_price": service.maximum_price,
        "currency": service.currency,
        "unit": service.unit,
        "availability_text": service.availability_text,
        "is_active": service.is_active,
        "created_at": service.created_at,
        "display_price": ServiceRead.model_validate(service).display_price,
        "category": {"id": category.id, "name": category.name},
        "subcategory": {"id": subcategory.id, "name": subcategory.name},
        "business": {
            "id": business.id,
            "name": business.name,
            "slug": business.slug,
            "verified": business.verified_at is not None,
            "locality": business.locality,
            "pincode": business.pincode,
            "latitude": business.latitude,
            "longitude": business.longitude,
        },
        "rating": None,
    }


@router.get("/services/{service_id}/mine")
async def my_service_details(
    service_id: uuid.UUID,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    service, business = await get_owned_service(db, service_id, owner)
    category = await db.get(Category, service.category_id)
    subcategory = await db.get(Subcategory, service.subcategory_id)
    return {
        "id": service.id,
        "business_id": service.business_id,
        "category_id": service.category_id,
        "subcategory_id": service.subcategory_id,
        "name": service.name,
        "description": service.description,
        "price_type": service.price_type.value,
        "starting_price": service.starting_price,
        "maximum_price": service.maximum_price,
        "currency": service.currency,
        "unit": service.unit,
        "availability_text": service.availability_text,
        "is_active": service.is_active,
        "created_at": service.created_at,
        "display_price": ServiceRead.model_validate(service).display_price,
        "category": {"id": category.id, "name": category.name},
        "subcategory": {"id": subcategory.id, "name": subcategory.name},
        "business": {
            "id": business.id, "name": business.name, "slug": business.slug,
            "verified": business.verified_at is not None, "locality": business.locality,
            "pincode": business.pincode, "latitude": business.latitude, "longitude": business.longitude,
        },
        "rating": None,
    }


@router.patch("/services/{service_id}", response_model=ServiceRead)
async def update_service(
    service_id: uuid.UUID,
    payload: ServiceCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Service:
    service, business = await get_owned_service(db, service_id, user)
    await validate_service_categories(db, payload.category_id, payload.subcategory_id)
    values = payload.model_dump()
    values["price_type"] = parse_price_type(values["price_type"])
    for field, value in values.items():
        setattr(service, field, value)
    if user.role != Role.ADMIN:
        business.status = BusinessStatus.PENDING
        business.verified_at = None
    await db.commit()
    await db.refresh(service)
    await hub.publish(
        business.owner_id,
        {"type": "business.availability", "business_id": str(business.id), "service_id": str(service.id)},
    )
    return service


@router.delete("/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_service(
    service_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    service, _ = await get_owned_service(db, service_id, user)
    service.is_deleted = True
    service.is_active = False
    await db.commit()


@router.post("/services/{service_id}/pricing", status_code=status.HTTP_201_CREATED)
async def add_service_pricing(
    service_id: uuid.UUID,
    payload: ServicePricingCreate,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_owned_service(db, service_id, owner)
    pricing = ServicePricing(
        service_id=service_id,
        **payload.model_dump(exclude={"price_type"}),
        price_type=parse_price_type(payload.price_type),
    )
    db.add(pricing)
    await db.commit()
    await db.refresh(pricing)
    return {"id": pricing.id, "label": pricing.label, "price": pricing.amount, "currency": pricing.currency}


@router.get("/services/{service_id}/pricing")
async def list_service_pricing(service_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> list[dict]:
    public_service = await db.scalar(
        select(Service)
        .join(Business, Business.id == Service.business_id)
        .where(
            Service.id == service_id,
            Service.is_active.is_(True),
            Service.is_deleted.is_(False),
            Business.status == BusinessStatus.APPROVED,
            Business.is_deleted.is_(False),
        )
    )
    if public_service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    rows = (
        await db.scalars(
            select(ServicePricing).where(ServicePricing.service_id == service_id, ServicePricing.is_active.is_(True))
        )
    ).all()
    return [
        {
            "id": row.id,
            "label": row.label,
            "price_type": row.price_type.value,
            "amount": row.amount,
            "maximum_amount": row.maximum_amount,
            "currency": row.currency,
            "display_price": "Contact for price" if row.amount is None else f"₹{row.amount}",
        }
        for row in rows
    ]


@router.patch("/services/{service_id}/pricing/{pricing_id}")
async def update_service_pricing(
    service_id: uuid.UUID,
    pricing_id: uuid.UUID,
    payload: ServicePricingCreate,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_owned_service(db, service_id, owner)
    pricing = await db.get(ServicePricing, pricing_id)
    if pricing is None or pricing.service_id != service_id:
        raise HTTPException(status_code=404, detail="Service pricing option not found")
    values = payload.model_dump(exclude={"price_type"})
    values["price_type"] = parse_price_type(payload.price_type)
    for field, value in values.items():
        setattr(pricing, field, value)
    await db.commit()
    return {"id": pricing.id, "label": pricing.label, "amount": pricing.amount, "price_type": pricing.price_type.value}


@router.delete("/services/{service_id}/pricing/{pricing_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disable_service_pricing(
    service_id: uuid.UUID,
    pricing_id: uuid.UUID,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> None:
    await get_owned_service(db, service_id, owner)
    pricing = await db.get(ServicePricing, pricing_id)
    if pricing is None or pricing.service_id != service_id:
        raise HTTPException(status_code=404, detail="Service pricing option not found")
    pricing.is_active = False
    await db.commit()


@router.post("/services/{service_id}/images", status_code=status.HTTP_201_CREATED)
async def upload_service_image(
    service_id: uuid.UUID,
    file: UploadFile = File(...),
    alt_text: str | None = Query(default=None, max_length=200),
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_owned_service(db, service_id, owner)
    path, url = await upload_image(file, f"services/{service_id}")
    image = ServiceImage(service_id=service_id, storage_path=path, image_url=url, alt_text=alt_text)
    db.add(image)
    await db.commit()
    return {"id": image.id, "url": url}


@router.get("/services/{service_id}/images")
async def list_service_images(service_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> list[dict]:
    public_service = await db.scalar(
        select(Service)
        .join(Business, Business.id == Service.business_id)
        .where(
            Service.id == service_id,
            Service.is_active.is_(True),
            Service.is_deleted.is_(False),
            Business.status == BusinessStatus.APPROVED,
            Business.is_deleted.is_(False),
        )
    )
    if public_service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    images = (
        await db.scalars(
            select(ServiceImage).where(ServiceImage.service_id == service_id).order_by(ServiceImage.sort_order)
        )
    ).all()
    return [{"id": image.id, "url": image.image_url, "alt_text": image.alt_text} for image in images]
