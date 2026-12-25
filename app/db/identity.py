import hashlib
import re
import secrets
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import GatewayError, forbidden, unauthorized
from app.db.models import ApiKey, Tenant, TenantPolicy
from app.telemetry import Metrics

IDENTITY_QUERY = (
    select(ApiKey, Tenant, TenantPolicy)
    .join(Tenant, ApiKey.tenant_id == Tenant.id)
    .outerjoin(TenantPolicy, Tenant.id == TenantPolicy.tenant_id)
)


@dataclass(frozen=True, slots=True)
class Identity:
    tenant_id: UUID
    key_id: UUID
    role: str
    allowed_models: frozenset[str]
    version: int
    tenant_rpm: int
    tenant_burst: int
    key_rpm: int
    key_burst: int
    exact_ttl_seconds: int = 0
    semantic_workload: str | None = None


def issue_key(tenant_id: UUID) -> tuple[ApiKey, str]:
    # The prefix is public. All 256 secret bits are independently generated.
    prefix = "cr_" + secrets.token_hex(8)
    raw = prefix + "." + secrets.token_urlsafe(32)
    key = ApiKey(
        tenant_id=tenant_id,
        secret_prefix=prefix,
        key_digest=hashlib.sha256(raw.encode()).digest(),
    )
    return key, raw


class Authenticator:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], metrics: Metrics | None = None
    ) -> None:
        self.metrics = metrics
        self.sessions = sessions

    async def authenticate(self, token: str) -> Identity:
        if not re.fullmatch(r"cr_[0-9a-f]{16}\.[A-Za-z0-9_-]{43}", token):
            raise unauthorized()
        query = IDENTITY_QUERY.where(ApiKey.secret_prefix == token.partition(".")[0])
        try:
            async with self.sessions() as session:
                if self.metrics:
                    with self.metrics.auth_checkout.time():
                        await session.connection()
                row = (await session.execute(query)).one_or_none()
        except Exception:
            raise GatewayError(503, "auth_unavailable", "Authentication unavailable.") from None

        if row is None:
            raise unauthorized()
        key, tenant, policy = row
        if (
            not secrets.compare_digest(key.key_digest, hashlib.sha256(token.encode()).digest())
            or key.status != "active"
            or key.revoked_at is not None
        ):
            raise unauthorized()
        if tenant.status != "active" or policy is None:
            raise forbidden()
        return Identity(
            tenant.id,
            key.id,
            key.role,
            frozenset(policy.allowed_models),
            policy.version,
            policy.tenant_rpm,
            policy.tenant_burst,
            policy.key_rpm,
            policy.key_burst,
            policy.exact_ttl_seconds,
            policy.semantic_workload,
        )
