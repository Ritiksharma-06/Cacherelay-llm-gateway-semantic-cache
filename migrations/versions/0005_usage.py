"""usage"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_requests",
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("key_id", sa.Uuid(), nullable=True),
        sa.Column("route", sa.String(length=32), nullable=False),
        sa.Column("route_alias", sa.String(length=64), nullable=True),
        sa.Column("provider", sa.String(length=32), nullable=True),
        sa.Column("model", sa.String(length=256), nullable=True),
        sa.Column("cache_outcome", sa.String(length=24), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("latency_ms", sa.Double(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "cache_outcome IN ('BYPASS','MISS','EXACT_HIT','SEMANTIC_HIT','COALESCED')"
        ),
        sa.CheckConstraint("status BETWEEN 100 AND 599 AND latency_ms >= 0"),
        sa.ForeignKeyConstraint(["key_id"], ["api_keys.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("request_id"),
    )
    op.create_index(op.f("ix_usage_requests_key_id"), "usage_requests", ["key_id"], unique=False)
    op.create_index("ix_usage_retention", "usage_requests", ["created_at"], unique=False)
    op.create_index(
        "ix_usage_tenant_page",
        "usage_requests",
        ["tenant_id", "created_at", "request_id"],
        unique=False,
    )
    op.create_table(
        "usage_attempts",
        sa.Column("attempt_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=256), nullable=False),
        sa.Column("retry", sa.Boolean(), nullable=False),
        sa.Column("fallback", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("latency_ms", sa.Double(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=True),
        sa.Column("tokens_out", sa.Integer(), nullable=True),
        sa.Column("price_version", sa.String(length=64), nullable=True),
        sa.Column("input_usd", sa.Numeric(precision=26, scale=12), nullable=True),
        sa.Column("output_usd", sa.Numeric(precision=26, scale=12), nullable=True),
        sa.Column("estimated_usd", sa.Numeric(precision=26, scale=12), nullable=True),
        sa.Column("billing", sa.String(length=16), nullable=False),
        sa.CheckConstraint("(billing = 'estimated') = (estimated_usd IS NOT NULL)"),
        sa.CheckConstraint("billing IN ('unknown','estimated')"),
        sa.CheckConstraint("kind IN ('generation','embedding')"),
        sa.CheckConstraint("ordinal BETWEEN 1 AND 7 AND latency_ms >= 0"),
        sa.CheckConstraint("tokens_in >= 0 AND tokens_out >= 0 AND estimated_usd >= 0"),
        sa.ForeignKeyConstraint(["request_id"], ["usage_requests.request_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("attempt_id"),
        sa.UniqueConstraint("request_id", "ordinal"),
    )


def downgrade() -> None:
    op.drop_table("usage_attempts")
    op.drop_index("ix_usage_tenant_page", table_name="usage_requests")
    op.drop_index("ix_usage_retention", table_name="usage_requests")
    op.drop_index(op.f("ix_usage_requests_key_id"), table_name="usage_requests")
    op.drop_table("usage_requests")
