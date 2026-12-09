import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.models import Role, User
from app.schemas import ProfileUpdate, RoleUpdate, UserRead
from app.security import get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=UserRead)
async def read_session(user: User = Depends(get_current_user)) -> User:
    return user


@router.put("/profile")
async def update_my_profile(
    payload: ProfileUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    from sqlalchemy import select

    from app.models import UserProfile

    profile = await db.scalar(select(UserProfile).where(UserProfile.user_id == user.id))
    if profile is None:
        profile = UserProfile(user_id=user.id)
        db.add(profile)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(profile, field, value)
    await db.commit()
    return {"message": "Profile updated"}
@router.put("/role", response_model=UserRead)
async def choose_role(
    payload: RoleUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    if user.role == Role.ADMIN:
        raise HTTPException(status_code=403, detail="Administrator roles cannot be changed here")
    user.role = Role(payload.role.value)
    await db.commit()
    await db.refresh(user)
    return user


@router.post("/logout")
async def logout(
    user: User = Depends(get_current_user),
    authorization: str | None = Header(default=None),
) -> dict:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_anon_key.get_secret_value():
        raise HTTPException(status_code=503, detail="Authentication provider is not configured")
    if authorization is None or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    token = authorization[7:]
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.post(
                f"{settings.supabase_issuer}/logout",
                headers={
                    "apikey": settings.supabase_anon_key.get_secret_value(),
                    "Authorization": f"Bearer {token}",
                },
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Authentication provider is unavailable") from exc
    if response.is_error:
        raise HTTPException(status_code=502, detail="Could not end the Supabase session")
    return {"message": "Signed out"}
