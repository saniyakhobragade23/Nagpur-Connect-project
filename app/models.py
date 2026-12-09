import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import JSON


class Base(DeclarativeBase):
    type_annotation_map = {dict: JSON().with_variant(JSONB, "postgresql")}


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Role(str, enum.Enum):
    CUSTOMER = "customer"
    OWNER = "owner"
    ADMIN = "admin"


class AccountStatus(str, enum.Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"


class BusinessStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUSPENDED = "suspended"


class PriceType(str, enum.Enum):
    FIXED = "fixed"
    STARTING = "starting"
    HOURLY = "hourly"
    PER_VISIT = "per_visit"
    PER_UNIT = "per_unit"
    QUOTE = "quote"


class BookingStatus(str, enum.Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class UUIDPrimaryKey:
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _enum_type(enum_class, name: str):
    return Enum(enum_class, name=name, values_callable=lambda items: [item.value for item in items])


ROLE_ENUM = _enum_type(Role, "user_role")
ACCOUNT_STATUS_ENUM = _enum_type(AccountStatus, "account_status")
BUSINESS_STATUS_ENUM = _enum_type(BusinessStatus, "business_status")
PRICE_TYPE_ENUM = _enum_type(PriceType, "price_type")
BOOKING_STATUS_ENUM = _enum_type(BookingStatus, "booking_status")


class User(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "users"

    email: Mapped[str | None] = mapped_column(String(320), unique=True, index=True)
    role: Mapped[Role] = mapped_column(ROLE_ENUM, default=Role.CUSTOMER, nullable=False)
    status: Mapped[AccountStatus] = mapped_column(
        ACCOUNT_STATUS_ENUM, default=AccountStatus.ACTIVE, nullable=False
    )
    profile: Mapped["UserProfile | None"] = relationship(back_populates="user", uselist=False)


class UserProfile(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "user_profiles"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    full_name: Mapped[str | None] = mapped_column(String(160))
    phone: Mapped[str | None] = mapped_column(String(20), index=True)
    avatar_url: Mapped[str | None] = mapped_column(String(1000))
    preferred_locality: Mapped[str | None] = mapped_column(String(120), index=True)
    preferred_pincode: Mapped[str | None] = mapped_column(String(6), index=True)
    user: Mapped[User] = relationship(back_populates="profile")


class Category(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("slug", name="uq_category_slug"),)

    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)


class Subcategory(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "subcategories"
    __table_args__ = (UniqueConstraint("category_id", "slug", name="uq_subcategory_category_slug"),)

    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)


class Business(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "businesses"
    __table_args__ = (
        Index("ix_businesses_search_name_trgm", text("name gin_trgm_ops"), postgresql_using="gin"),
        Index("ix_businesses_city_locality_pin", "city", "locality", "pincode"),
    )

    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    phone: Mapped[str | None] = mapped_column(String(20))
    email: Mapped[str | None] = mapped_column(String(320))
    city: Mapped[str] = mapped_column(String(100), default="Nagpur", nullable=False, index=True)
    locality: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    area: Mapped[str | None] = mapped_column(String(120))
    pincode: Mapped[str] = mapped_column(String(6), nullable=False, index=True)
    address: Mapped[str | None] = mapped_column(String(300))
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    status: Mapped[BusinessStatus] = mapped_column(
        BUSINESS_STATUS_ENUM, default=BusinessStatus.PENDING, nullable=False, index=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)


class BusinessDocument(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "business_documents"

    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    document_type: Mapped[str] = mapped_column(String(60), nullable=False)
    review_status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)


class Service(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "services"
    __table_args__ = (
        CheckConstraint("starting_price IS NULL OR starting_price >= 0", name="ck_service_price_nonnegative"),
        Index("ix_services_category_active", "category_id", "is_active"),
        Index("ix_services_search_text", text("to_tsvector('simple', coalesce(name, '') || ' ' || coalesce(description, ''))"), postgresql_using="gin"),
        Index("ix_services_search_name_trgm", text("name gin_trgm_ops"), postgresql_using="gin"),
    )

    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("categories.id", ondelete="RESTRICT"), index=True)
    subcategory_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("subcategories.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    price_type: Mapped[PriceType] = mapped_column(PRICE_TYPE_ENUM, nullable=False)
    starting_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    maximum_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    unit: Mapped[str | None] = mapped_column(String(60))
    extra_charges: Mapped[list | None] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    availability_text: Mapped[str | None] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ServiceImage(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "service_images"

    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), index=True)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    image_url: Mapped[str] = mapped_column(String(1200), nullable=False)
    alt_text: Mapped[str | None] = mapped_column(String(200))
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ServicePricing(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "service_pricing"
    __table_args__ = (CheckConstraint("amount IS NULL OR amount >= 0", name="ck_service_pricing_amount_nonnegative"),)

    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    price_type: Mapped[PriceType] = mapped_column(PRICE_TYPE_ENUM, nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    maximum_amount: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    unit: Mapped[str | None] = mapped_column(String(60))
    currency: Mapped[str] = mapped_column(String(3), default="INR", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ServiceArea(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "service_areas"
    __table_args__ = (Index("ix_service_areas_locality_pin", "locality", "pincode"),)

    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    city: Mapped[str] = mapped_column(String(100), default="Nagpur", nullable=False)
    locality: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    area: Mapped[str | None] = mapped_column(String(120))
    pincode: Mapped[str] = mapped_column(String(6), nullable=False, index=True)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    radius_km: Mapped[Decimal | None] = mapped_column(Numeric(7, 2))


class BusinessHour(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "business_hours"
    __table_args__ = (UniqueConstraint("business_id", "weekday", name="uq_business_hours_weekday"),)

    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="CASCADE"), index=True)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    opens_at: Mapped[str | None] = mapped_column(String(5))
    closes_at: Mapped[str | None] = mapped_column(String(5))
    is_closed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Booking(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "bookings"
    __table_args__ = (
        Index("ix_bookings_customer_status", "customer_id", "status"),
        Index("ix_bookings_business_status", "business_id", "status"),
    )

    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="RESTRICT"), index=True)
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"), index=True)
    preferred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[BookingStatus] = mapped_column(
        BOOKING_STATUS_ENUM, default=BookingStatus.PENDING, nullable=False, index=True
    )
    customer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(20), nullable=False)
    locality: Mapped[str] = mapped_column(String(120), nullable=False)
    pincode: Mapped[str] = mapped_column(String(6), nullable=False)
    private_address: Mapped[str | None] = mapped_column(String(400))
    customer_note: Mapped[str | None] = mapped_column(Text)
    quoted_price: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))


class BookingStatusHistory(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "booking_status_history"

    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    changed_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    old_status: Mapped[BookingStatus | None] = mapped_column(BOOKING_STATUS_ENUM)
    new_status: Mapped[BookingStatus] = mapped_column(BOOKING_STATUS_ENUM)
    note: Mapped[str | None] = mapped_column(String(500))


class Enquiry(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "enquiries"

    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="RESTRICT"), index=True)
    service_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("services.id", ondelete="SET NULL"), index=True)
    preferred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False, index=True)


class EnquiryMessage(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "enquiry_messages"

    enquiry_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("enquiries.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_urls: Mapped[list | None] = mapped_column(JSON().with_variant(JSONB, "postgresql"))


class Review(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "reviews"
    __table_args__ = (
        UniqueConstraint("booking_id", name="uq_review_booking"),
        CheckConstraint("rating >= 1 AND rating <= 5", name="ck_review_rating_range"),
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bookings.id", ondelete="RESTRICT"), index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="RESTRICT"), index=True)
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"), index=True)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str | None] = mapped_column(Text)
    owner_response: Mapped[str | None] = mapped_column(Text)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Wishlist(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "wishlists"
    __table_args__ = (UniqueConstraint("user_id", "service_id", name="uq_wishlist_user_service"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), index=True)


class Notification(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "notifications"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(String(500), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Conversation(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "conversations"
    __table_args__ = (UniqueConstraint("customer_id", "business_id", name="uq_conversation_customer_business"),)

    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    business_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("businesses.id", ondelete="RESTRICT"), index=True)


class Message(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "messages"

    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    attachment_urls: Mapped[list | None] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Report(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "reports"

    reporter_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    target_type: Mapped[str] = mapped_column(String(30), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False, index=True)


class AdminAction(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "admin_actions"

    admin_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    details: Mapped[dict | None] = mapped_column(JSON().with_variant(JSONB, "postgresql"))


class LocalityCatalog(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "locality_catalog"
    __table_args__ = (UniqueConstraint("city", "locality", "pincode", name="uq_locality_catalog_entry"),)

    city: Mapped[str] = mapped_column(String(100), default="Nagpur", nullable=False)
    locality: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    pincode: Mapped[str] = mapped_column(String(6), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Announcement(UUIDPrimaryKey, TimestampMixin, Base):
    __tablename__ = "announcements"

    admin_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    body: Mapped[str] = mapped_column(String(2000), nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)


class SearchEvent(UUIDPrimaryKey, Base):
    __tablename__ = "search_events"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
