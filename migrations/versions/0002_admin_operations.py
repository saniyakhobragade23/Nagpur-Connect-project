"""Add secure admin operations metadata and catalogs.

Revision ID: 0002_admin_operations
Revises: 0001_initial
"""
from alembic import op

revision = "0002_admin_operations"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE businesses ADD COLUMN is_featured BOOLEAN NOT NULL DEFAULT FALSE")
    op.execute("CREATE INDEX ix_businesses_is_featured ON businesses (is_featured)")
    op.execute(
        "CREATE TABLE locality_catalog ("
        "id UUID PRIMARY KEY, city VARCHAR(100) NOT NULL DEFAULT 'Nagpur', "
        "locality VARCHAR(120) NOT NULL, pincode VARCHAR(6) NOT NULL, "
        "is_active BOOLEAN NOT NULL DEFAULT TRUE, "
        "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), "
        "CONSTRAINT uq_locality_catalog_entry UNIQUE (city, locality, pincode))"
    )
    op.execute("CREATE INDEX ix_locality_catalog_locality ON locality_catalog (locality)")
    op.execute("CREATE INDEX ix_locality_catalog_pincode ON locality_catalog (pincode)")
    op.execute(
        "CREATE TABLE announcements ("
        "id UUID PRIMARY KEY, admin_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT, "
        "title VARCHAR(180) NOT NULL, body VARCHAR(2000) NOT NULL, "
        "is_published BOOLEAN NOT NULL DEFAULT TRUE, "
        "created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    op.execute("CREATE INDEX ix_announcements_admin_id ON announcements (admin_id)")
    op.execute("CREATE INDEX ix_announcements_is_published ON announcements (is_published)")
    op.execute(
        "CREATE TABLE search_events (id UUID PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    op.execute("CREATE INDEX ix_search_events_created_at ON search_events (created_at)")
    op.execute("ALTER TABLE locality_catalog ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE announcements ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE search_events ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS search_events")
    op.execute("DROP TABLE IF EXISTS announcements")
    op.execute("DROP TABLE IF EXISTS locality_catalog")
    op.execute("DROP INDEX IF EXISTS ix_businesses_is_featured")
    op.execute("ALTER TABLE businesses DROP COLUMN IF EXISTS is_featured")
