"""Tenant identities, revocable credentials and versioned admission policy."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("status IN ('active','disabled')"),
    )
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "tenant_id", sa.Uuid(), sa.ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("secret_prefix", sa.String(19), nullable=False, unique=True),
        sa.Column("key_digest", sa.LargeBinary(), nullable=False, unique=True),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("role", sa.String(16), server_default="member", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('active','revoked')"),
        sa.CheckConstraint("role IN ('member','admin')"),
        sa.CheckConstraint("octet_length(key_digest) = 32"),
    )
    op.create_index("ix_api_keys_tenant_id", "api_keys", ["tenant_id"])
    op.create_table(
        "tenant_policies",
        sa.Column(
            "tenant_id",
            sa.Uuid(),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("allowed_models", postgresql.ARRAY(sa.String(64)), nullable=False),
        sa.Column("tenant_rpm", sa.Integer(), server_default="600", nullable=False),
        sa.Column("tenant_burst", sa.Integer(), server_default="100", nullable=False),
        sa.Column("key_rpm", sa.Integer(), server_default="120", nullable=False),
        sa.Column("key_burst", sa.Integer(), server_default="20", nullable=False),
        sa.CheckConstraint("version > 0"),
        sa.CheckConstraint("tenant_rpm BETWEEN 1 AND 600000"),
        sa.CheckConstraint("key_rpm BETWEEN 1 AND 600000"),
        sa.CheckConstraint("tenant_burst BETWEEN 1 AND 10000"),
        sa.CheckConstraint("key_burst BETWEEN 1 AND 10000"),
        sa.CheckConstraint("cardinality(allowed_models) <= 64"),
    )


def downgrade() -> None:
    op.drop_table("tenant_policies")
    op.drop_table("api_keys")
    op.drop_table("tenants")
