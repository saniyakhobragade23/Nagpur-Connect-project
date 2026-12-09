"""Create marketplace schema with row-level security enabled.

Revision ID: 0001_initial
Revises:
"""
from pathlib import Path

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    sql_path = Path(__file__).parents[1] / "sql" / "initial_schema.sql"
    for statement in sql_path.read_text(encoding="utf-8").split(";"):
        statement = statement.strip()
        if statement:
            op.execute(statement)


def downgrade() -> None:
    tables = [
        "admin_actions", "reports", "messages", "conversations", "notifications", "wishlists",
        "reviews", "enquiry_messages", "enquiries", "booking_status_history", "bookings",
        "business_hours", "service_areas", "service_pricing", "service_images", "services",
        "business_documents", "businesses", "subcategories", "categories", "user_profiles", "users",
    ]
    for table in tables:
        op.execute(f'DROP TABLE IF EXISTS "{table}" CASCADE')
    for enum_name in ("booking_status", "price_type", "business_status", "account_status", "user_role"):
        op.execute(f'DROP TYPE IF EXISTS "{enum_name}"')
