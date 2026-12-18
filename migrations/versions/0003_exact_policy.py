"""Zero TTL keeps existing tenants opted out of response caching."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "tenant_policies",
        sa.Column("exact_ttl_seconds", sa.Integer(), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "exact_ttl_bounds", "tenant_policies", "exact_ttl_seconds BETWEEN 0 AND 86400"
    )


def downgrade() -> None:
    op.drop_constraint("exact_ttl_bounds", "tenant_policies", type_="check")
    op.drop_column("tenant_policies", "exact_ttl_seconds")
