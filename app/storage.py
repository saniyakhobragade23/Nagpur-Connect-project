import io
import uuid

import httpx
from fastapi import HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError

from app.config import get_settings

ALLOWED_IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


def validate_public_storage_urls(urls: list[str]) -> None:
    settings = get_settings()
    prefix = f"{settings.supabase_url}/storage/v1/object/public/{settings.supabase_storage_bucket}/"
    if urls and (not settings.supabase_url or any(not url.startswith(prefix) for url in urls)):
        raise HTTPException(status_code=422, detail="Attachments must be uploaded to Nagpur Connect storage")


async def upload_image(file: UploadFile, folder: str) -> tuple[str, str]:
    settings = get_settings()
    service_key = settings.supabase_service_role_key.get_secret_value()
    if not settings.supabase_url or not service_key:
        raise HTTPException(status_code=503, detail="File storage is not configured")
    extension = ALLOWED_IMAGE_TYPES.get(file.content_type or "")
    if extension is None:
        raise HTTPException(status_code=415, detail="Only JPEG, PNG and WebP images are supported")
    content = await file.read(settings.max_upload_bytes + 1)
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Image is empty or exceeds the upload size limit")
    try:
        image = Image.open(io.BytesIO(content))
        if image.width * image.height > 40_000_000:
            raise HTTPException(status_code=413, detail="Image dimensions exceed the supported limit")
        expected_format = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[file.content_type or ""]
        if image.format != expected_format:
            raise HTTPException(status_code=415, detail="Image content does not match the declared file type")
        image.verify()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=415, detail="The uploaded file is not a valid image") from exc

    path = f"{folder}/{uuid.uuid4().hex}.{extension}"
    base_url = f"{settings.supabase_url}/storage/v1"
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": file.content_type or "application/octet-stream",
        "x-upsert": "false",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"{base_url}/object/{settings.supabase_storage_bucket}/{path}",
                content=content,
                headers=headers,
            )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Image storage provider is unavailable") from exc
    if response.is_error:
        raise HTTPException(status_code=502, detail="Image storage provider rejected the upload")
    return path, f"{base_url}/object/public/{settings.supabase_storage_bucket}/{path}"


async def upload_business_document(file: UploadFile, folder: str) -> str:
    settings = get_settings()
    service_key = settings.supabase_service_role_key.get_secret_value()
    content_type = file.content_type or ""
    if not settings.supabase_url or not service_key:
        raise HTTPException(status_code=503, detail="File storage is not configured")
    if content_type not in {"application/pdf", *ALLOWED_IMAGE_TYPES}:
        raise HTTPException(status_code=415, detail="Upload a PDF, JPEG, PNG or WebP document")
    content = await file.read(settings.max_upload_bytes + 1)
    if not content or len(content) > settings.max_upload_bytes:
        raise HTTPException(status_code=413, detail="Document is empty or exceeds the upload size limit")
    if content_type == "application/pdf":
        if not content.startswith(b"%PDF-"):
            raise HTTPException(status_code=415, detail="The uploaded file is not a valid PDF")
        extension = "pdf"
    else:
        try:
            image = Image.open(io.BytesIO(content))
            if image.width * image.height > 40_000_000:
                raise HTTPException(status_code=413, detail="Image dimensions exceed the supported limit")
            expected_format = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[content_type]
            if image.format != expected_format:
                raise HTTPException(status_code=415, detail="Document content does not match the declared file type")
            image.verify()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            raise HTTPException(status_code=415, detail="The uploaded document is invalid") from exc
        extension = ALLOWED_IMAGE_TYPES[content_type]

    path = f"{folder}/{uuid.uuid4().hex}.{extension}"
    storage_url = f"{settings.supabase_url}/storage/v1/object/{settings.supabase_document_bucket}/{path}"
    headers = {
        "apikey": service_key,
        "Authorization": f"Bearer {service_key}",
        "Content-Type": content_type,
        "x-upsert": "false",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(storage_url, content=content, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Document storage provider is unavailable") from exc
    if response.is_error:
        raise HTTPException(status_code=502, detail="Document storage provider rejected the upload")
    return path
