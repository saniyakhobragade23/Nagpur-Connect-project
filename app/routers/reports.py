from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Business, Report, Review, Service, User
from app.schemas import ReportCreate
from app.security import get_current_user

router = APIRouter(prefix="/reports", tags=["reports"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_report(
    payload: ReportCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    model = {"business": Business, "service": Service, "review": Review, "user": User}[payload.target_type]
    target = await db.get(model, payload.target_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Report target not found")
    report = Report(
        reporter_id=user.id,
        target_type=payload.target_type,
        target_id=payload.target_id,
        reason=payload.reason,
        details=payload.details,
    )
    db.add(report)
    await db.commit()
    await db.refresh(report)
    return {"id": report.id, "status": report.status, "created_at": report.created_at}
