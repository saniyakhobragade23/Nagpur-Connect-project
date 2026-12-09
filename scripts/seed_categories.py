import asyncio
import re
import uuid

from sqlalchemy import select

from app.db import get_session_factory
from app.models import Category, Subcategory

TREE = {
    "Home Services": {
        "Electrician": ["Electrical repairs", "Wiring", "Fans and lights"],
        "Plumbing": ["Pipe repairs", "Bathroom fittings", "Water tanks"],
        "Carpentry": ["Furniture repairs", "Custom carpentry"],
        "Painting": ["Interior painting", "Exterior painting"],
        "AC Repair": ["AC servicing", "Installation", "Gas refill"],
        "RO Repair": ["Water purifier service", "Filter replacement"],
        "Cleaning": ["Deep cleaning", "Sofa cleaning"],
        "Pest Control": ["General pest control", "Termite treatment"],
    },
    "Automobile": {
        "Car Repair": ["Car servicing", "Battery and tyres", "Car wash"],
        "Bike Repair": ["Bike servicing", "Roadside repair"],
    },
    "Beauty and Salon": {
        "Salon at Home": ["Hair care", "Makeup", "Nail care"],
    },
    "Healthcare": {
        "Physiotherapy": ["Home physiotherapy", "Rehabilitation"],
        "Home Nursing": ["Nursing care", "Elder care"],
    },
    "Education": {
        "Home Tutors": ["School tuition", "Test preparation"],
        "Music Lessons": ["Vocal lessons", "Instrument lessons"],
    },
    "Transport": {
        "Packers and Movers": ["Local shifting", "Packing service"],
        "Vehicle Rental": ["Car rental", "Two-wheeler rental"],
    },
    "Electronics Repair": {
        "Mobile Repair": ["Screen repair", "Device diagnostics"],
        "Appliance Repair": ["Refrigerator repair", "Washing machine repair"],
    },
    "Legal Services": {
        "Legal Consultation": ["Property advice", "Business consultation"],
        "Documentation": ["Agreement drafting", "Notary assistance"],
    },
    "Events": {
        "Event Photography": ["Wedding photography", "Event coverage"],
        "Catering": ["Small gatherings", "Event catering"],
    },
    "Shops": {"Local Shops": ["Groceries", "Speciality stores"]},
    "Pets": {"Pet Care": ["Pet grooming", "Pet sitting"]},
    "Other Services": {"Other Local Services": ["Tailoring", "Gardening"]},
}
NAMESPACE = uuid.UUID("52f45a5e-dde0-4b54-a9cd-6a7292534f53")


def slugify(value: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", value.casefold())).strip("-")


def stable_id(kind: str, slug: str) -> uuid.UUID:
    return uuid.uuid5(NAMESPACE, f"{kind}:{slug}")


async def seed() -> None:
    factory = get_session_factory()
    async with factory() as db:
        for root_name, children in TREE.items():
            root_slug = slugify(root_name)
            root_id = stable_id("category", root_slug)
            root = await db.get(Category, root_id)
            if root is None:
                root = Category(id=root_id, name=root_name, slug=root_slug, sort_order=len(TREE))
                db.add(root)
                await db.flush()
            else:
                root.name = root_name
                root.is_active = True
            for position, (child_name, leaf_names) in enumerate(children.items()):
                child_slug = slugify(child_name)
                child_id = stable_id("category", child_slug)
                child = await db.get(Category, child_id)
                if child is None:
                    child = Category(
                        id=child_id,
                        parent_id=root.id,
                        name=child_name,
                        slug=child_slug,
                        sort_order=position,
                    )
                    db.add(child)
                    await db.flush()
                else:
                    child.parent_id = root.id
                    child.name = child_name
                    child.is_active = True
                for sub_position, leaf_name in enumerate(leaf_names):
                    leaf_slug = slugify(leaf_name)
                    sub_id = stable_id("subcategory", f"{child_slug}:{leaf_slug}")
                    subcategory = await db.get(Subcategory, sub_id)
                    if subcategory is None:
                        db.add(
                            Subcategory(
                                id=sub_id,
                                category_id=child.id,
                                name=leaf_name,
                                slug=leaf_slug,
                                sort_order=sub_position,
                            )
                        )
                    else:
                        subcategory.category_id = child.id
                        subcategory.name = leaf_name
                        subcategory.is_active = True
        await db.commit()
    print("Nagpur Connect categories and subcategories seeded.")


if __name__ == "__main__":
    asyncio.run(seed())
