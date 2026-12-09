import re
import uuid
from datetime import datetime
from decimal import Decimal
from enum import Enum
from datetime import time

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator


class APIModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, str_strip_whitespace=True, extra="forbid")


class RoleChoice(str, Enum):
    CUSTOMER = "customer"
    OWNER = "owner"


class RoleUpdate(APIModel):
    role: RoleChoice


class ProfileUpdate(APIModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    phone: str | None = Field(default=None, max_length=20)
    preferred_locality: str | None = Field(default=None, max_length=120)
    preferred_pincode: str | None = Field(default=None, pattern=r"^\d{6}$")

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"\+?[0-9 -]{8,18}", value):
            raise ValueError("Enter a valid phone number")
        return value


class UserRead(APIModel):
    id: uuid.UUID
    email: str | None
    role: str
    status: str
    created_at: datetime


class CategoryCreate(APIModel):
    name: str = Field(min_length=2, max_length=100)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    parent_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int = Field(default=0, ge=0, le=100_000)


class CategoryUpdate(APIModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    slug: str | None = Field(default=None, min_length=2, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    parent_id: uuid.UUID | None = None
    description: str | None = Field(default=None, max_length=2000)
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    is_active: bool | None = None


class SubcategoryUpdate(APIModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    slug: str | None = Field(default=None, min_length=2, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    sort_order: int | None = Field(default=None, ge=0, le=100_000)
    is_active: bool | None = None


class SubcategoryCreate(APIModel):
    category_id: uuid.UUID
    name: str = Field(min_length=2, max_length=100)
    slug: str = Field(min_length=2, max_length=120, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    sort_order: int = Field(default=0, ge=0, le=100_000)


class BusinessCreate(APIModel):
    name: str = Field(min_length=2, max_length=180)
    description: str | None = Field(default=None, max_length=10_000)
    phone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=320)
    city: str = Field(default="Nagpur", min_length=2, max_length=100)
    locality: str = Field(min_length=2, max_length=120)
    area: str | None = Field(default=None, max_length=120)
    pincode: str = Field(pattern=r"^\d{6}$")
    address: str | None = Field(default=None, max_length=300)
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)


class BusinessRead(APIModel):
    id: uuid.UUID
    owner_id: uuid.UUID
    name: str
    slug: str
    description: str | None
    city: str
    locality: str
    area: str | None
    pincode: str
    latitude: Decimal | None
    longitude: Decimal | None
    status: str
    verified_at: datetime | None
    is_featured: bool = False
    created_at: datetime


class BusinessOwnerRead(BusinessRead):
    phone: str | None
    email: str | None
    address: str | None


class ServiceCreate(APIModel):
    category_id: uuid.UUID
    subcategory_id: uuid.UUID
    name: str = Field(min_length=3, max_length=180)
    description: str | None = Field(default=None, max_length=10_000)
    price_type: str
    starting_price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    maximum_price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    unit: str | None = Field(default=None, max_length=60)
    extra_charges: list[dict[str, str | float | int]] | None = Field(default=None, max_length=20)
    availability_text: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_price(self) -> "ServiceCreate":
        if self.price_type not in {"fixed", "starting", "hourly", "per_visit", "per_unit", "quote"}:
            raise ValueError("Unsupported price type")
        if self.price_type == "quote" and (self.starting_price is not None or self.maximum_price is not None):
            raise ValueError("Quote-only services must not specify a price")
        if self.price_type != "quote" and self.starting_price is None:
            raise ValueError("Enter your own starting price or choose custom quotation")
        if self.maximum_price is not None and self.starting_price is not None:
            if self.maximum_price < self.starting_price:
                raise ValueError("Maximum price must be greater than or equal to starting price")
        return self


class ServiceRead(APIModel):
    id: uuid.UUID
    business_id: uuid.UUID
    category_id: uuid.UUID
    subcategory_id: uuid.UUID
    name: str
    description: str | None
    price_type: str
    starting_price: Decimal | None
    maximum_price: Decimal | None
    currency: str
    unit: str | None
    availability_text: str | None
    is_active: bool
    created_at: datetime

    @computed_field
    @property
    def display_price(self) -> str:
        price_type = getattr(self.price_type, "value", self.price_type)
        if self.starting_price is None or price_type == "quote":
            return "Contact for price"
        if price_type == "starting":
            return f"Starting from ₹{self.starting_price}"
        if price_type == "hourly":
            return f"₹{self.starting_price} per hour"
        if price_type == "per_visit":
            return f"₹{self.starting_price} per visit"
        if price_type == "per_unit":
            return f"₹{self.starting_price} per unit"
        return f"₹{self.starting_price}"


class ServiceAreaCreate(APIModel):
    locality: str = Field(min_length=2, max_length=120)
    area: str | None = Field(default=None, max_length=120)
    pincode: str = Field(pattern=r"^\d{6}$")
    latitude: Decimal | None = Field(default=None, ge=-90, le=90)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180)
    radius_km: Decimal | None = Field(default=None, ge=0, le=500)


class ServicePricingCreate(APIModel):
    label: str = Field(min_length=2, max_length=120)
    price_type: str
    amount: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    maximum_amount: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    unit: str | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def validate_price(self) -> "ServicePricingCreate":
        if self.price_type not in {"fixed", "starting", "hourly", "per_visit", "per_unit", "quote"}:
            raise ValueError("Unsupported price type")
        if self.price_type == "quote" and self.amount is not None:
            raise ValueError("Quote-only prices cannot specify an amount")
        if self.price_type != "quote" and self.amount is None:
            raise ValueError("Enter a price or choose custom quotation")
        if self.maximum_amount is not None and self.amount is not None and self.maximum_amount < self.amount:
            raise ValueError("Maximum price must be greater than or equal to amount")
        return self


class BusinessHourInput(APIModel):
    weekday: int = Field(ge=0, le=6)
    opens_at: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    closes_at: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    is_closed: bool = False

    @field_validator("opens_at", "closes_at")
    @classmethod
    def valid_time(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                time.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("Time must be a valid 24-hour HH:MM value") from exc
        return value


class BookingCreate(APIModel):
    service_id: uuid.UUID
    preferred_at: datetime
    customer_name: str = Field(min_length=2, max_length=160)
    customer_phone: str = Field(min_length=10, max_length=20)
    locality: str = Field(min_length=2, max_length=120)
    pincode: str = Field(pattern=r"^\d{6}$")
    private_address: str | None = Field(default=None, max_length=400)
    customer_note: str | None = Field(default=None, max_length=2000)

    @field_validator("customer_phone")
    @classmethod
    def phone_format(cls, value: str) -> str:
        if not re.fullmatch(r"\+?[0-9 -]{8,18}", value):
            raise ValueError("Enter a valid phone number")
        return value

    @field_validator("preferred_at")
    @classmethod
    def booking_not_in_past(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("preferred_at must include a timezone")
        if value <= datetime.now(value.tzinfo):
            raise ValueError("preferred_at must be in the future")
        return value


class BookingStatusUpdate(APIModel):
    status: str
    note: str | None = Field(default=None, max_length=500)

    @field_validator("status")
    @classmethod
    def supported_status(cls, value: str) -> str:
        if value not in {"accepted", "rejected", "cancelled", "in_progress", "completed"}:
            raise ValueError("Unsupported booking status")
        return value


class EnquiryCreate(APIModel):
    business_id: uuid.UUID
    service_id: uuid.UUID | None = None
    message: str = Field(min_length=2, max_length=5000)
    preferred_at: datetime | None = None
    attachment_urls: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("preferred_at")
    @classmethod
    def preferred_time_has_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("preferred_at must include a timezone")
        return value


class EnquiryReply(APIModel):
    message: str = Field(min_length=1, max_length=5000)
    attachment_urls: list[str] = Field(default_factory=list, max_length=5)


class ConversationCreate(APIModel):
    business_id: uuid.UUID


class MessageCreate(APIModel):
    conversation_id: uuid.UUID
    body: str = Field(min_length=1, max_length=5000)
    attachment_urls: list[str] = Field(default_factory=list, max_length=5)


class ReviewCreate(APIModel):
    booking_id: uuid.UUID
    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=3000)


class ReviewResponse(APIModel):
    response: str = Field(min_length=2, max_length=2000)


class ReportCreate(APIModel):
    target_type: str
    target_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=100)
    details: str | None = Field(default=None, max_length=3000)

    @field_validator("target_type")
    @classmethod
    def valid_target(cls, value: str) -> str:
        if value not in {"business", "service", "review", "user"}:
            raise ValueError("Unsupported report target")
        return value


class PageMetadata(APIModel):
    page: int
    limit: int
    total: int
    pages: int


class PaginatedServices(APIModel):
    items: list[dict]
    pagination: PageMetadata
