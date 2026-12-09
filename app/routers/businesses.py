import uuid

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import (
    Business,
    BusinessDocument,
    BusinessHour,
    BusinessStatus,
    LocalityCatalog,
    Role,
    ServiceArea,
    User,
)
from app.realtime import hub
from app.schemas import BusinessCreate, BusinessOwnerRead, BusinessRead, BusinessHourInput, ServiceAreaCreate
from app.security import get_current_user, require_roles
from app.services import get_owned_business, unique_business_slug
from app.storage import upload_business_document, upload_image

router = APIRouter(prefix="/businesses", tags=["businesses"])


@router.get("/localities")
async def list_localities(db: AsyncSession = Depends(get_db)) -> list[dict[str, str]]:
    rows = (
        await db.execute(
            select(LocalityCatalog.locality, LocalityCatalog.pincode, LocalityCatalog.city)
            .where(LocalityCatalog.is_active.is_(True))
            .order_by(LocalityCatalog.locality, LocalityCatalog.pincode)
        )
    ).all()
    return [{"locality": locality, "pincode": pincode, "city": city} for locality, pincode, city in rows]


@router.post("", response_model=BusinessRead, status_code=status.HTTP_201_CREATED)
async def create_business(
    payload: BusinessCreate,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> Business:
    business = Business(owner_id=owner.id, slug=await unique_business_slug(db, payload.name), **payload.model_dump())
    db.add(business)
    await db.commit()
    await db.refresh(business)
    return business


@router.get("/mine", response_model=list[BusinessRead])
async def my_businesses(
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> list[Business]:
    return list(
        (
            await db.scalars(
                select(Business).where(Business.owner_id == owner.id, Business.is_deleted.is_(False)).order_by(Business.created_at.desc())
            )
        ).all()
    )


@router.get("/mine/{business_id}", response_model=BusinessOwnerRead)
async def my_business_details(
    business_id: uuid.UUID,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> Business:
    return await get_owned_business(db, business_id, owner)


@router.get("", response_model=list[BusinessRead])
async def list_businesses(
    locality: str | None = Query(default=None, max_length=120),
    pincode: str | None = Query(default=None, pattern=r"^\d{6}$"),
    featured_only: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> list[Business]:
    query = select(Business).where(
        Business.status == BusinessStatus.APPROVED,
        Business.is_deleted.is_(False),
    )
    if locality:
        query = query.where(Business.locality.ilike(locality.strip()))
    if pincode:
        query = query.where(Business.pincode == pincode)
    if featured_only:
        query = query.where(Business.is_featured.is_(True))
    return list((await db.scalars(query.order_by(Business.created_at.desc()).offset(offset).limit(limit))).all())


@router.get("/{slug}", response_model=BusinessRead)
async def business_profile(slug: str, db: AsyncSession = Depends(get_db)) -> Business:
    business = await db.scalar(
        select(Business).where(
            Business.slug == slug,
            Business.status == BusinessStatus.APPROVED,
            Business.is_deleted.is_(False),
        )
    )
    if business is None:
        raise HTTPException(status_code=404, detail="Business not found")
    return business


@router.put("/{business_id}", response_model=BusinessRead)
async def update_business(
    business_id: uuid.UUID,
    payload: BusinessCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Business:
    business = await get_owned_business(db, business_id, user)
    values = payload.model_dump()
    if values["name"] != business.name:
        values["slug"] = await unique_business_slug(db, values["name"])
    for field, value in values.items():
        setattr(business, field, value)
    if user.role != Role.ADMIN:
        business.status = BusinessStatus.PENDING
        business.verified_at = None
    await db.commit()
    await db.refresh(business)
    return business


@router.post("/{business_id}/service-areas", status_code=status.HTTP_201_CREATED)
async def add_service_area(
    business_id: uuid.UUID,
    payload: ServiceAreaCreate,
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_owned_business(db, business_id, owner)
    area = ServiceArea(business_id=business_id, city="Nagpur", **payload.model_dump())
    db.add(area)
    await db.commit()
    await db.refresh(area)
    return {"id": area.id, "locality": area.locality, "pincode": area.pincode, "radius_km": area.radius_km}


@router.put("/{business_id}/hours")
async def set_business_hours(
    business_id: uuid.UUID,
    hours: list[BusinessHourInput],
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if len(hours) > 7 or len({item.weekday for item in hours}) != len(hours):
        raise HTTPException(status_code=422, detail="Provide at most one entry per weekday")
    await get_owned_business(db, business_id, owner)
    for item in hours:
        existing = await db.scalar(
            select(BusinessHour).where(BusinessHour.business_id == business_id, BusinessHour.weekday == item.weekday)
        )
        if existing is None:
            existing = BusinessHour(business_id=business_id, weekday=item.weekday)
            db.add(existing)
        for field, value in item.model_dump().items():
            setattr(existing, field, value)
    await db.commit()
    await hub.publish(
        owner.id,
        {"type": "business.availability", "business_id": str(business_id), "changed": "hours"},
    )
    return {"message": "Business hours updated", "days_updated": len(hours)}


@router.post("/{business_id}/images", status_code=status.HTTP_201_CREATED)
async def upload_business_image(
    business_id: uuid.UUID,
    file: UploadFile = File(...),
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_owned_business(db, business_id, owner)
    path, url = await upload_image(file, f"businesses/{business_id}")
    document = BusinessDocument(business_id=business_id, storage_path=path, document_type="business_image")
    db.add(document)
    await db.commit()
    return {"id": document.id, "url": url}


@router.post("/{business_id}/documents", status_code=status.HTTP_201_CREATED)
async def upload_business_document_route(
    business_id: uuid.UUID,
    file: UploadFile = File(...),
    document_type: str = Query(pattern="^(business_registration|identity|address|other)$"),
    owner: User = Depends(require_roles(Role.OWNER)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    await get_owned_business(db, business_id, owner)
    path = await upload_business_document(file, f"businesses/{business_id}/documents")
    document = BusinessDocument(
        business_id=business_id,
        storage_path=path,
        document_type=document_type,
    )
    db.add(document)
    await db.commit()
    return {"id": document.id, "document_type": document.document_type, "review_status": document.review_status}
