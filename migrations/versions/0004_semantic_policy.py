"""No semantic workloads approved by default."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenant_policies", sa.Column("semantic_workload", sa.String(64)))


def downgrade() -> None:
    op.drop_column("tenant_policies", "semantic_workload")
