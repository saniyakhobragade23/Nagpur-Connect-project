from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Announcement

router = APIRouter(prefix="/announcements", tags=["announcements"])


@router.get("")
async def public_announcements(
    limit: int = Query(default=5, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    records = (
        await db.scalars(
            select(Announcement)
            .where(Announcement.is_published.is_(True))
            .order_by(Announcement.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        {"id": row.id, "title": row.title, "body": row.body, "created_at": row.created_at}
        for row in records
    ]
