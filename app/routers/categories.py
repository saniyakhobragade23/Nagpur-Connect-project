import uuid

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import Category, Role, Subcategory, User
from app.schemas import CategoryCreate, CategoryUpdate, SubcategoryCreate, SubcategoryUpdate
from app.security import require_roles
from app.services import record_admin_action

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("")
async def list_categories(db: AsyncSession = Depends(get_db)) -> list[dict]:
    categories = (
        await db.scalars(select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order, Category.name))
    ).all()
    subcategories = (
        await db.scalars(select(Subcategory).where(Subcategory.is_active.is_(True)).order_by(Subcategory.sort_order))
    ).all()
    children: dict[uuid.UUID, list[dict]] = {}
    for subcategory in subcategories:
        children.setdefault(subcategory.category_id, []).append(
            {"id": subcategory.id, "name": subcategory.name, "slug": subcategory.slug}
        )
    return [
        {
            "id": category.id,
            "parent_id": category.parent_id,
            "name": category.name,
            "slug": category.slug,
            "description": category.description,
            "subcategories": children.get(category.id, []),
        }
        for category in categories
    ]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: CategoryCreate,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if payload.parent_id is not None and await db.get(Category, payload.parent_id) is None:
        raise HTTPException(status_code=404, detail="Parent category not found")
    category = Category(**payload.model_dump())
    db.add(category)
    await db.flush()
    await record_admin_action(db, admin.id, "category.create", "category", category.id)
    await db.commit()
    return {"id": category.id, "name": category.name, "slug": category.slug, "parent_id": category.parent_id}


@router.patch("/{category_id}")
async def update_category(
    category_id: uuid.UUID,
    payload: CategoryUpdate,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    category = await db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found")
    values = payload.model_dump(exclude_unset=True)
    parent_id = values.get("parent_id")
    while parent_id is not None:
        if parent_id == category.id:
            raise HTTPException(status_code=422, detail="Category hierarchy cannot contain a cycle")
        parent = await db.get(Category, parent_id)
        if parent is None:
            raise HTTPException(status_code=404, detail="Parent category not found")
        parent_id = parent.parent_id
    for field, value in values.items():
        setattr(category, field, value)
    await record_admin_action(db, admin.id, "category.update", "category", category.id, values)
    await db.commit()
    return {"id": category.id, "name": category.name, "slug": category.slug, "is_active": category.is_active}


@router.post("/subcategories", status_code=status.HTTP_201_CREATED)
async def create_subcategory(
    payload: SubcategoryCreate,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    category = await db.get(Category, payload.category_id)
    if category is None or not category.is_active:
        raise HTTPException(status_code=404, detail="Active parent category not found")
    subcategory = Subcategory(**payload.model_dump())
    db.add(subcategory)
    await db.flush()
    await record_admin_action(db, admin.id, "subcategory.create", "subcategory", subcategory.id)
    await db.commit()
    return {"id": subcategory.id, "category_id": subcategory.category_id, "name": subcategory.name}


@router.patch("/subcategories/{subcategory_id}")
async def update_subcategory(
    subcategory_id: uuid.UUID,
    payload: SubcategoryUpdate,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> dict:
    subcategory = await db.get(Subcategory, subcategory_id)
    if subcategory is None:
        raise HTTPException(status_code=404, detail="Subcategory not found")
    allowed = payload.model_dump(exclude_unset=True)
    for field, value in allowed.items():
        setattr(subcategory, field, value)
    await record_admin_action(db, admin.id, "subcategory.update", "subcategory", subcategory.id, allowed)
    await db.commit()
    return {"id": subcategory.id, "category_id": subcategory.category_id, "name": subcategory.name, "is_active": subcategory.is_active}


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disable_category(
    category_id: uuid.UUID,
    admin: User = Depends(require_roles(Role.ADMIN)),
    db: AsyncSession = Depends(get_db),
) -> Response:
    category = await db.get(Category, category_id)
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found")
    category.is_active = False
    await record_admin_action(db, admin.id, "category.disable", "category", category.id)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
