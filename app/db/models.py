from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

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
        UniqueConstraint("tenant_id", "id", name="uq_api_keys_tenant_id"),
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


class UsageRequest(Base):
    __tablename__ = "usage_requests"
    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_id", "key_id"],
            ["api_keys.tenant_id", "api_keys.id"],
            name="fk_usage_tenant_key",
            ondelete="SET NULL (key_id)",
        ),
        Index("ix_usage_tenant_page", "tenant_id", "created_at", "request_id"),
        Index("ix_usage_retention", "created_at"),
        CheckConstraint("status BETWEEN 100 AND 599 AND latency_ms >= 0"),
        CheckConstraint(
            "cache_outcome IN ('BYPASS','MISS','EXACT_HIT','SEMANTIC_HIT','COALESCED')"
        ),
    )

    request_id: Mapped[UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    key_id: Mapped[UUID | None] = mapped_column(index=True)
    route: Mapped[str] = mapped_column(String(32))
    route_alias: Mapped[str | None] = mapped_column(String(64))
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(256))
    cache_outcome: Mapped[str] = mapped_column(String(24))
    status: Mapped[int]
    latency_ms: Mapped[float]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[list["UsageAttempt"]] = relationship(
        order_by="UsageAttempt.ordinal", lazy="raise"
    )


class UsageAttempt(Base):
    __tablename__ = "usage_attempts"
    __table_args__ = (
        UniqueConstraint("request_id", "ordinal"),
        CheckConstraint("ordinal BETWEEN 1 AND 7 AND latency_ms >= 0"),
        CheckConstraint("kind IN ('generation','embedding')"),
        CheckConstraint("tokens_in >= 0 AND tokens_out >= 0 AND estimated_usd >= 0"),
        CheckConstraint("billing IN ('unknown','estimated')"),
        CheckConstraint("(billing = 'estimated') = (estimated_usd IS NOT NULL)"),
    )
    attempt_id: Mapped[UUID] = mapped_column(primary_key=True)
    request_id: Mapped[UUID] = mapped_column(
        ForeignKey("usage_requests.request_id", ondelete="CASCADE")
    )
    ordinal: Mapped[int]
    kind: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(256))
    retry: Mapped[bool]
    fallback: Mapped[bool]
    status: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    latency_ms: Mapped[float]
    tokens_in: Mapped[int | None]
    tokens_out: Mapped[int | None]
    price_version: Mapped[str | None] = mapped_column(String(64))
    input_usd: Mapped[Decimal | None] = mapped_column(Numeric(26, 12))
    output_usd: Mapped[Decimal | None] = mapped_column(Numeric(26, 12))
    estimated_usd: Mapped[Decimal | None] = mapped_column(Numeric(26, 12))
    billing: Mapped[str] = mapped_column(String(16))
