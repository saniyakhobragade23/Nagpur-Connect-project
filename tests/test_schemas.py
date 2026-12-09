from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.models import PriceType
from app.schemas import BookingCreate, RoleUpdate, ServiceCreate
from app.services import displayed_price


def test_custom_quote_has_no_invented_price() -> None:
    service = ServiceCreate(
        category_id=uuid4(),
        subcategory_id=uuid4(),
        name="Custom electrical work",
        price_type="quote",
    )
    assert service.starting_price is None
    assert displayed_price(PriceType.QUOTE, service.starting_price) == "Contact for price"


def test_service_requires_owner_entered_price_unless_custom_quote() -> None:
    with pytest.raises(ValidationError, match="starting price"):
        ServiceCreate(
            category_id=uuid4(),
            subcategory_id=uuid4(),
            name="Electrical repair",
            price_type="fixed",
        )
    with pytest.raises(ValidationError, match="greater than or equal"):
        ServiceCreate(
            category_id=uuid4(),
            subcategory_id=uuid4(),
            name="Electrical repair",
            price_type="starting",
            starting_price=Decimal("500"),
            maximum_price=Decimal("200"),
        )


def test_booking_rejects_timezone_naive_or_past_appointments() -> None:
    base = {
        "service_id": uuid4(),
        "customer_name": "Asha Patil",
        "customer_phone": "9876543210",
        "locality": "Dharampeth",
        "pincode": "440010",
    }
    with pytest.raises(ValidationError, match="timezone"):
        BookingCreate(**base, preferred_at=datetime.now())
    with pytest.raises(ValidationError, match="future"):
        BookingCreate(**base, preferred_at=datetime.now(timezone.utc) - timedelta(minutes=5))


def test_booking_requires_india_mobile_format_and_pincode() -> None:
    with pytest.raises(ValidationError):
        BookingCreate(
            service_id=uuid4(),
            preferred_at=datetime.now(timezone.utc) + timedelta(days=1),
            customer_name="Asha Patil",
            customer_phone="1234567890",
            locality="Dharampeth",
            pincode="44001",
        )


def test_public_role_selection_cannot_choose_admin() -> None:
    with pytest.raises(ValidationError):
        RoleUpdate(role="admin")
