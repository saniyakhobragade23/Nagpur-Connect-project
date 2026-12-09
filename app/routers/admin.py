import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.models import (
    AccountStatus,
    AdminAction,
    Announcement,
    Booking,
    BookingStatus,
    Business,
    BusinessDocument,
    BusinessStatus,
    LocalityCatalog,
    Report,
    Review,
    Role,
    SearchEvent,
    Service,
    User,
)
from app.realtime import hub
from app.security import require_roles
from app.services import create_notification, record_admin_action

router = APIRouter(prefix="/admin", tags=["admin"])


class UserModeration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "suspended", "deleted"] | None = None
    role: Literal["customer", "owner"] | None = None
    note: str | None = Field(default=None, max_length=500)


class ReportModeration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["resolved", "dismissed"]
    note: str | None = Field(default=None, max_length=500)
    action: Literal["none", "suspend_target"] = "none"


class BusinessDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=500)


class DocumentDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=500)


class LocalityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: str = Field(default="Nagpur", min_length=2, max_length=100)
    locality: str = Field(min_length=2, max_length=120)
    pincode: str = Field(pattern=r"^\d{6}$")


class AnnouncementInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=2, max_length=180)
    body: str = Field(min_length=2, max_length=2000)
    is_published: bool = True


@router.get("/analytics")
async def analytics(
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return {
        "users": await db.scalar(select(func.count(User.id))),
        "customers": await db.scalar(select(func.count(User.id)).where(User.role == Role.CUSTOMER)),
        "owners": await db.scalar(select(func.count(User.id)).where(User.role == Role.OWNER)),
        "businesses": await db.scalar(
            select(func.count(Business.id)).where(Business.is_deleted.is_(False))
        ),
        "registrations_30d": await db.scalar(
            select(func.count(User.id)).where(User.created_at >= datetime.now(timezone.utc) - timedelta(days=30))
        ),
        "registrations_today": await db.scalar(
            select(func.count(User.id)).where(
                User.created_at >= datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            )
        ),
        "active_businesses": await db.scalar(
            select(func.count(Business.id)).where(Business.status == BusinessStatus.APPROVED, Business.is_deleted.is_(False))
        ),
        "pending_verification": await db.scalar(
            select(func.count(Business.id)).where(Business.status == BusinessStatus.PENDING, Business.is_deleted.is_(False))
        ),
        "active_services": await db.scalar(
            select(func.count(Service.id)).where(Service.is_active.is_(True), Service.is_deleted.is_(False))
        ),
        "bookings": await db.scalar(select(func.count(Booking.id))),
        "completed_bookings": await db.scalar(
            select(func.count(Booking.id)).where(Booking.status == BookingStatus.COMPLETED)
        ),
        "searches_30d": await db.scalar(
            select(func.count(SearchEvent.id)).where(
                SearchEvent.created_at >= datetime.now(timezone.utc) - timedelta(days=30)
            )
        ),
        "open_reports": await db.scalar(select(func.count(Report.id)).where(Report.status == "open")),
    }


@router.get("/users")
async def list_users(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    status_filter: AccountStatus | None = Query(default=None, alias="status"),
    role_filter: str | None = Query(default=None, alias="role", pattern="^(customer|owner|admin)$"),
    q: str | None = Query(default=None, max_length=120),
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    query = select(User)
    if status_filter is not None:
        query = query.where(User.status == status_filter)
    if role_filter is not None:
        query = query.where(User.role == Role(role_filter))
    if q:
        query = query.where(User.email.ilike(f"%{q.strip()}%"))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    users = (await db.scalars(query.order_by(User.created_at.desc()).offset((page - 1) * limit).limit(limit))).all()
    return {
        "items": [
            {"id": user.id, "email": user.email, "role": user.role.value, "status": user.status.value, "created_at": user.created_at}
            for user in users
        ],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


@router.patch("/users/{user_id}")
async def moderate_user(
    user_id: uuid.UUID,
    payload: UserModeration,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    target = await db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if target.role == Role.ADMIN or target.id == admin.id:
        raise HTTPException(status_code=403, detail="Administrator accounts cannot be changed here")
    if payload.role is None and payload.status is None:
        raise HTTPException(status_code=422, detail="Provide a role or account status change")
    changes = payload.model_dump(exclude_none=True)
    if payload.role is not None:
        target.role = Role(payload.role)
    if payload.status is not None:
        target.status = AccountStatus(payload.status)
    await record_admin_action(db, admin.id, "user.moderate", "user", target.id, changes)
    await db.commit()
    return {"id": target.id, "role": target.role.value, "status": target.status.value}


@router.patch("/businesses/{business_id}/moderation")
async def moderate_business(
    business_id: uuid.UUID,
    payload: dict,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    action = payload.get("action")
    if action not in {"suspend", "restore", "remove"}:
        raise HTTPException(status_code=422, detail="action must be suspend, restore or remove")
    business = await db.get(Business, business_id)
    if business is None or business.is_deleted:
        raise HTTPException(status_code=404, detail="Business not found")
    if action == "suspend":
        business.status = BusinessStatus.SUSPENDED
        business.verified_at = None
    elif action == "restore":
        business.status = BusinessStatus.PENDING
        business.verified_at = None
    else:
        business.is_deleted = True
        business.is_featured = False
        business.verified_at = None
    await record_admin_action(
        db, admin.id, f"business.{action}", "business", business.id, {"note": payload.get("note")}
    )
    await db.commit()
    return {"id": business.id, "status": business.status.value, "is_deleted": business.is_deleted}


@router.get("/businesses")
async def list_businesses(
    status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|approved|rejected|suspended)$"),
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    query = select(Business).where(Business.is_deleted.is_(False))
    if status_filter:
        query = query.where(Business.status == BusinessStatus(status_filter))
    if q:
        query = query.where(Business.name.ilike(f"%{q.strip()}%"))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    businesses = (
        await db.scalars(query.order_by(Business.created_at.desc()).offset((page - 1) * limit).limit(limit))
    ).all()
    return {
        "items": [
            {"id": item.id, "owner_id": item.owner_id, "name": item.name, "slug": item.slug,
             "locality": item.locality, "pincode": item.pincode, "status": item.status.value,
             "is_featured": item.is_featured, "created_at": item.created_at}
            for item in businesses
        ],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


@router.get("/businesses/pending")
async def pending_businesses(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await list_businesses("pending", None, page, limit, admin, db)


@router.patch("/businesses/{business_id}/decision")
async def decide_business(
    business_id: uuid.UUID,
    payload: BusinessDecision,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    business = await db.get(Business, business_id)
    if business is None or business.is_deleted:
        raise HTTPException(status_code=404, detail="Business not found")
    decision = payload.decision
    if decision == "approve":
        documents = (
            await db.scalars(
                select(BusinessDocument).where(
                    BusinessDocument.business_id == business.id,
                    BusinessDocument.document_type != "business_image",
                )
            )
        ).all()
        if not documents or any(document.review_status != "approved" for document in documents):
            raise HTTPException(
                status_code=409,
                detail="Approve all submitted verification documents before approving the business",
            )
    business.status = BusinessStatus.APPROVED if decision == "approve" else BusinessStatus.REJECTED
    business.verified_at = datetime.now(timezone.utc) if decision == "approve" else None
    await record_admin_action(
        db, admin.id, f"business.{decision}", "business", business.id, {"note": payload.note}
    )
    notification_title = "Business approved" if decision == "approve" else "Business rejected"
    notification = await create_notification(
        db,
        business.owner_id,
        f"business.{decision}",
        notification_title,
        "Your business verification status has been updated.",
        {"business_id": str(business.id), "status": business.status.value},
    )
    await db.commit()
    await hub.publish(
        business.owner_id,
        {"type": "business.verification", "business_id": str(business.id), "status": business.status.value},
    )
    return {"id": business.id, "status": business.status.value, "notification_id": notification.id}


@router.patch("/businesses/{business_id}/featured")
async def set_business_featured(
    business_id: uuid.UUID,
    payload: dict,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    featured = payload.get("is_featured")
    if not isinstance(featured, bool):
        raise HTTPException(status_code=422, detail="is_featured must be a boolean")
    business = await db.get(Business, business_id)
    if business is None or business.is_deleted:
        raise HTTPException(status_code=404, detail="Business not found")
    if featured and business.status != BusinessStatus.APPROVED:
        raise HTTPException(status_code=409, detail="Only approved businesses may be featured")
    business.is_featured = featured
    await record_admin_action(db, admin.id, "business.featured", "business", business.id, {"is_featured": featured})
    await db.commit()
    return {"id": business.id, "is_featured": business.is_featured}


@router.get("/reports")
async def list_reports(
    status_filter: str = Query(default="open", alias="status", pattern="^(open|resolved|dismissed)$"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    q: str | None = Query(default=None, max_length=120),
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    query = select(Report).where(Report.status == status_filter)
    if q:
        query = query.where(
            Report.reason.ilike(f"%{q.strip()}%")
            | Report.target_type.ilike(f"%{q.strip()}%")
            | Report.details.ilike(f"%{q.strip()}%")
        )
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    reports = (await db.scalars(query.order_by(Report.created_at).offset((page - 1) * limit).limit(limit))).all()
    return {
        "items": [
            {"id": report.id, "reporter_id": report.reporter_id, "target_type": report.target_type, "target_id": report.target_id, "reason": report.reason, "details": report.details, "status": report.status, "created_at": report.created_at}
            for report in reports
        ],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


@router.patch("/reports/{report_id}")
async def moderate_report(
    report_id: uuid.UUID,
    payload: ReportModeration,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    report = await db.get(Report, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    report.status = payload.status
    if payload.action == "suspend_target":
        if report.target_type == "business":
            target = await db.get(Business, report.target_id)
            if target is not None:
                target.status = BusinessStatus.SUSPENDED
                target.verified_at = None
        elif report.target_type == "service":
            target = await db.get(Service, report.target_id)
            if target is not None:
                target.is_active = False
        elif report.target_type == "review":
            target = await db.get(Review, report.target_id)
            if target is not None:
                target.is_hidden = True
        elif report.target_type == "user":
            target = await db.get(User, report.target_id)
            if target is not None:
                if target.role == Role.ADMIN:
                    raise HTTPException(status_code=403, detail="Administrator accounts cannot be suspended here")
                target.status = AccountStatus.SUSPENDED
    await record_admin_action(
        db, admin.id, "report.moderate", "report", report.id, payload.model_dump()
    )
    await db.commit()
    return {"id": report.id, "status": report.status}


@router.patch("/services/{service_id}/moderation")
async def moderate_service(
    service_id: uuid.UUID,
    payload: dict,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    action = payload.get("action")
    if action not in {"remove", "restore"}:
        raise HTTPException(status_code=422, detail="action must be remove or restore")
    service = await db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Service not found")
    service.is_deleted = action == "remove"
    service.is_active = action == "restore"
    await record_admin_action(db, admin.id, f"service.{action}", "service", service.id, {"note": payload.get("note")})
    await db.commit()
    return {"id": service.id, "is_active": service.is_active, "is_deleted": service.is_deleted}


@router.get("/services")
async def list_services(
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    include_deleted: bool = False,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    query = select(Service, Business).join(Business, Business.id == Service.business_id)
    if not include_deleted:
        query = query.where(Service.is_deleted.is_(False))
    if q:
        query = query.where(Service.name.ilike(f"%{q.strip()}%") | Business.name.ilike(f"%{q.strip()}%"))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.execute(query.order_by(Service.created_at.desc()).offset((page - 1) * limit).limit(limit))).all()
    return {
        "items": [
            {"id": service.id, "name": service.name, "business_id": business.id, "business_name": business.name,
             "is_active": service.is_active, "is_deleted": service.is_deleted, "created_at": service.created_at}
            for service, business in rows
        ],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


@router.patch("/businesses/{business_id}/documents/{document_id}")
async def decide_business_document(
    business_id: uuid.UUID,
    document_id: uuid.UUID,
    payload: DocumentDecision,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    document = await db.get(BusinessDocument, document_id)
    if document is None or document.business_id != business_id:
        raise HTTPException(status_code=404, detail="Business document not found")
    document.review_status = payload.decision
    await record_admin_action(
        db, admin.id, f"business.document.{payload.decision}", "business_document", document.id,
        {"business_id": str(business_id), "note": payload.note},
    )
    await db.commit()
    return {"id": document.id, "review_status": document.review_status}


@router.get("/localities")
async def list_localities(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    q: str | None = Query(default=None, max_length=120),
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    query = select(LocalityCatalog)
    if q:
        query = query.where(LocalityCatalog.locality.ilike(f"%{q.strip()}%") | LocalityCatalog.pincode.ilike(f"%{q.strip()}%"))
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.scalars(query.order_by(LocalityCatalog.locality).offset((page - 1) * limit).limit(limit))).all()
    return {"items": [{"id": item.id, "city": item.city, "locality": item.locality, "pincode": item.pincode, "is_active": item.is_active} for item in rows],
            "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit}}


@router.post("/localities", status_code=201)
async def create_locality(
    payload: LocalityInput,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    item = LocalityCatalog(**payload.model_dump())
    db.add(item)
    await db.flush()
    await record_admin_action(db, admin.id, "locality.create", "locality", item.id, payload.model_dump())
    await db.commit()
    return {"id": item.id, "city": item.city, "locality": item.locality, "pincode": item.pincode, "is_active": item.is_active}


@router.patch("/localities/{locality_id}")
async def update_locality(
    locality_id: uuid.UUID,
    payload: dict,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    item = await db.get(LocalityCatalog, locality_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Locality not found")
    if set(payload) != {"is_active"} or not isinstance(payload["is_active"], bool):
        raise HTTPException(status_code=422, detail="Only is_active can be changed")
    item.is_active = payload["is_active"]
    await record_admin_action(db, admin.id, "locality.update", "locality", item.id, payload)
    await db.commit()
    return {"id": item.id, "is_active": item.is_active}


@router.get("/announcements")
async def list_announcements(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    query = select(Announcement)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = (await db.scalars(query.order_by(Announcement.created_at.desc()).offset((page - 1) * limit).limit(limit))).all()
    return {"items": [{"id": item.id, "title": item.title, "body": item.body, "is_published": item.is_published, "created_at": item.created_at} for item in rows],
            "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit}}


@router.post("/announcements", status_code=201)
async def create_announcement(
    payload: AnnouncementInput,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    item = Announcement(admin_id=admin.id, **payload.model_dump())
    db.add(item)
    await db.flush()
    await record_admin_action(db, admin.id, "announcement.create", "announcement", item.id,
                              {"title": item.title, "is_published": item.is_published})
    await db.commit()
    return {"id": item.id, "title": item.title, "body": item.body, "is_published": item.is_published}


@router.get("/actions")
async def list_admin_actions(
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    total = await db.scalar(select(func.count(AdminAction.id))) or 0
    actions = (
        await db.scalars(
            select(AdminAction).order_by(AdminAction.created_at.desc()).offset((page - 1) * limit).limit(limit)
        )
    ).all()
    return {
        "items": [
            {"id": action.id, "admin_id": action.admin_id, "action": action.action, "target_type": action.target_type,
             "target_id": action.target_id, "details": action.details, "created_at": action.created_at}
            for action in actions
        ],
        "pagination": {"page": page, "limit": limit, "total": total, "pages": (total + limit - 1) // limit},
    }


@router.get("/businesses/{business_id}/documents")
async def business_documents(
    business_id: uuid.UUID,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    from app.models import BusinessDocument

    settings = get_settings()
    service_key = settings.supabase_service_role_key.get_secret_value()
    if not service_key:
        raise HTTPException(status_code=503, detail="Private document storage is not configured")
    documents = (
        await db.scalars(
            select(BusinessDocument)
            .where(
                BusinessDocument.business_id == business_id,
                BusinessDocument.document_type != "business_image",
            )
            .order_by(BusinessDocument.created_at)
        )
    ).all()
    items = []
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            for document in documents:
                response = await client.post(
                    f"{settings.supabase_url}/storage/v1/object/sign/{settings.supabase_document_bucket}/{document.storage_path}",
                    headers={"apikey": service_key, "Authorization": f"Bearer {service_key}"},
                    json={"expiresIn": 60},
                )
                if response.is_error:
                    raise HTTPException(status_code=502, detail="Could not create a private document link")
                signed_path = response.json().get("signedURL")
                if not isinstance(signed_path, str):
                    raise HTTPException(status_code=502, detail="Storage provider returned an invalid document link")
                signed_url = signed_path if signed_path.startswith("http") else f"{settings.supabase_url}/storage/v1{signed_path}"
                items.append(
                    {
                        "id": document.id,
                        "document_type": document.document_type,
                        "review_status": document.review_status,
                        "signed_url": signed_url,
                    }
                )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Private document storage is unavailable") from exc
    return items
