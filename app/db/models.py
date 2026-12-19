from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db.postgres import Base as Base


class Tenant(Base):
    __tablename__ = "tenants"
    __table_args__ = (CheckConstraint("status IN ('active','disabled')"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApiKey(Base):
    __tablename__ = "api_keys"
    __table_args__ = (
        CheckConstraint("status IN ('active','revoked')"),
        CheckConstraint("role IN ('member','admin')"),
        CheckConstraint("octet_length(key_digest) = 32"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    secret_prefix: Mapped[str] = mapped_column(String(19), unique=True)
    key_digest: Mapped[bytes] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    role: Mapped[str] = mapped_column(String(16), server_default="member")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TenantPolicy(Base):
    __tablename__ = "tenant_policies"
    __table_args__ = (
        CheckConstraint("version > 0"),
        CheckConstraint("tenant_rpm BETWEEN 1 AND 600000"),
        CheckConstraint("key_rpm BETWEEN 1 AND 600000"),
        CheckConstraint("tenant_burst BETWEEN 1 AND 10000"),
        CheckConstraint("key_burst BETWEEN 1 AND 10000"),
        CheckConstraint("cardinality(allowed_models) <= 64"),
        CheckConstraint("exact_ttl_seconds BETWEEN 0 AND 86400", name="exact_ttl_bounds"),
    )

    tenant_id: Mapped[UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(server_default="1")
    allowed_models: Mapped[list[str]] = mapped_column(ARRAY(String(64)))
    tenant_rpm: Mapped[int] = mapped_column(server_default="600")
    tenant_burst: Mapped[int] = mapped_column(server_default="100")
    key_rpm: Mapped[int] = mapped_column(server_default="120")
    key_burst: Mapped[int] = mapped_column(server_default="20")
    exact_ttl_seconds: Mapped[int] = mapped_column(server_default="0")
    semantic_workload: Mapped[str | None] = mapped_column(String(64))
