"""Bind the historical actor to the authenticated tenant (PostgreSQL 15+)."""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_api_keys_tenant_id", "api_keys", ["tenant_id", "id"])
    op.create_foreign_key(
        "fk_usage_tenant_key",
        "usage_requests",
        "api_keys",
        ["tenant_id", "key_id"],
        ["tenant_id", "id"],
        ondelete="SET NULL (key_id)",
    )
    op.drop_constraint("usage_requests_key_id_fkey", "usage_requests", type_="foreignkey")


def downgrade() -> None:
    op.create_foreign_key(
        "usage_requests_key_id_fkey",
        "usage_requests",
        "api_keys",
        ["key_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.drop_constraint("fk_usage_tenant_key", "usage_requests", type_="foreignkey")
    op.drop_constraint("uq_api_keys_tenant_id", "api_keys", type_="unique")
