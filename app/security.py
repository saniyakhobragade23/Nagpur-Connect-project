import time
from dataclasses import dataclass
from uuid import UUID

import httpx
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWK
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.models import AccountStatus, Role, User

bearer = HTTPBearer(auto_error=False)
_jwks_cache: dict[str, tuple[float, list[dict]]] = {}
_JWKS_TTL_SECONDS = 300


@dataclass(frozen=True)
class TokenIdentity:
    user_id: UUID
    email: str | None
    claims: dict


async def verify_access_token(token: str) -> TokenIdentity:
    settings = get_settings()
    if not settings.supabase_url:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        kid = header.get("kid")
        if algorithm not in {"ES256", "RS256"} or not isinstance(kid, str):
            raise jwt.InvalidTokenError("Unsupported signing algorithm or key")

        cached = _jwks_cache.get(settings.supabase_jwks_url)
        if cached is None or cached[0] <= time.monotonic():
            async with httpx.AsyncClient(timeout=5) as client:
                response = await client.get(settings.supabase_jwks_url)
                response.raise_for_status()
            keys = response.json().get("keys", [])
            if not isinstance(keys, list) or not keys:
                raise jwt.InvalidKeyError("Supabase returned no signing keys")
            _jwks_cache[settings.supabase_jwks_url] = (time.monotonic() + _JWKS_TTL_SECONDS, keys)
        else:
            keys = cached[1]

        jwk_data = next((key for key in keys if key.get("kid") == kid), None)
        if jwk_data is None:
            _jwks_cache.pop(settings.supabase_jwks_url, None)
            raise jwt.InvalidTokenError("Unknown signing key")
        signing_key = PyJWK.from_dict(jwk_data, algorithm=algorithm).key
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=[algorithm],
            audience=settings.supabase_jwt_audience,
            issuer=settings.supabase_issuer,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
        user_id = UUID(claims["sub"])
        email = claims.get("email")
        if email is not None and not isinstance(email, str):
            raise jwt.InvalidTokenError("Invalid email claim")
        return TokenIdentity(user_id=user_id, email=email, claims=claims)
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not validate authentication token",
        ) from exc
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    identity = await verify_access_token(credentials.credentials)
    user = await db.scalar(select(User).where(User.id == identity.user_id))
    bootstrap_admin = str(identity.user_id) in get_settings().bootstrap_admin_user_ids
    if user is None:
        user = User(
            id=identity.user_id,
            email=identity.email,
            role=Role.ADMIN if bootstrap_admin else Role.CUSTOMER,
        )
        db.add(user)
        try:
            await db.flush()
            await db.commit()
            await db.refresh(user)
        except IntegrityError:
            await db.rollback()
            user = await db.scalar(select(User).where(User.id == identity.user_id))
            if user is None:
                raise HTTPException(status_code=409, detail="Could not initialize user account")
    if user.status != AccountStatus.ACTIVE:
        raise HTTPException(status_code=403, detail="This account is not active")
    if bootstrap_admin and user.role != Role.ADMIN:
        user.role = Role.ADMIN
        await db.commit()
        await db.refresh(user)
    return user


def require_roles(*roles: Role):
    async def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="You do not have permission to perform this action")
        return user

    return dependency
