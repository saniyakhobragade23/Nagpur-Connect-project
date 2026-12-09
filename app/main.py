import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.cache import close_redis, get_redis
from app.config import get_settings
from app.db import dispose_engine, get_session_factory
from app.routers import admin, announcements, auth, bookings, businesses, categories, enquiries, messages, notifications, reports, reviews, search, services, users, wishlist

settings = get_settings()
logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)
_rate_buckets: dict[str, tuple[int, int]] = {}
_last_bucket_cleanup = 0


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_redis()
    await dispose_engine()


app = FastAPI(
    title=settings.app_name,
    description="REST and WebSocket API for Nagpur Connect local services marketplace.",
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
    max_age=600,
)


@app.middleware("http")
async def rate_limit_requests(request: Request, call_next):
    global _last_bucket_cleanup
    if request.url.path in {"/health", "/health/ready"}:
        return await call_next(request)
    window = int(time.time() // 60)
    client_host = request.client.host if request.client else "unknown"
    redis = await get_redis()
    if redis is not None:
        key = f"rate:{client_host}:{window}"
        try:
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 120)
        except RedisError:
            logger.warning("Redis rate limiter unavailable; using process-local limit")
            redis = None
    if redis is None:
        key = f"{client_host}:{window}"
        count, _ = _rate_buckets.get(key, (0, window))
        count += 1
        _rate_buckets[key] = (count, window)
        if time.monotonic() - _last_bucket_cleanup > 300:
            expired = [item for item, (_, bucket) in _rate_buckets.items() if bucket < window - 1]
            for item in expired:
                _rate_buckets.pop(item, None)
            _last_bucket_cleanup = time.monotonic()
    if count > settings.rate_limit_per_minute:
        return JSONResponse(
            status_code=429,
            content={"detail": "Rate limit exceeded. Try again shortly."},
            headers={"Retry-After": "60"},
        )
    return await call_next(request)


@app.exception_handler(IntegrityError)
async def integrity_error_handler(_: Request, exc: IntegrityError) -> JSONResponse:
    logger.info("Database constraint rejected a request: %s", exc.orig.__class__.__name__)
    return JSONResponse(status_code=409, content={"detail": "The requested change conflicts with existing data"})


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(exc.errors())})


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(_: Request, exc: SQLAlchemyError) -> JSONResponse:
    logger.exception("Database operation failed", exc_info=exc)
    return JSONResponse(status_code=503, content={"detail": "Database operation is temporarily unavailable"})


@app.get("/health", tags=["health"])
async def health() -> dict:
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
async def readiness() -> dict:
    try:
        factory = get_session_factory()
        async with factory() as db:
            await db.execute(text("SELECT 1"))
    except (HTTPException, SQLAlchemyError, RuntimeError) as exc:
        logger.warning("Readiness check failed: %s", type(exc).__name__)
        return JSONResponse(status_code=503, content={"status": "not_ready", "dependency": "database"})
    return {"status": "ready", "database": "connected"}


api_prefix = settings.api_v1_prefix
for route in (
    auth.router,
    users.router,
    categories.router,
    businesses.router,
    services.router,
    search.router,
    bookings.router,
    enquiries.router,
    reviews.router,
    wishlist.router,
    messages.router,
    notifications.router,
    reports.router,
    admin.router,
    announcements.router,
):
    app.include_router(route, prefix=api_prefix)
