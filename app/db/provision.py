"""Provision a new tenant. Run as a CLI and capture stdout privately."""

import argparse
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.cache.faq import WORKLOAD
from app.core.config import Settings
from app.db.identity import issue_key
from app.db.models import Tenant, TenantPolicy
from app.db.postgres import create_engine


async def provision(
    settings: Settings,
    name: str,
    allow_openai: bool,
    *,
    allow_ollama: bool = False,
    allow_alias: tuple[str, ...] = (),
    exact_ttl_seconds: int = 0,
    approve_faq: bool = False,
    admin: bool = False,
) -> str:
    if not name.strip() or len(name) > 128:
        raise ValueError("Enter a tenant name of 1 to 128 characters.")
    if not 0 <= exact_ttl_seconds <= 86400:
        raise ValueError("Exact TTL must be between 0 and 86400 seconds.")
    if approve_faq and not exact_ttl_seconds:
        raise ValueError("FAQ reuse requires a positive exact TTL.")
    aliases = ["fake-chat"]
    if allow_openai:
        if settings.cacherelay_openai_api_key is None:
            raise ValueError("Configure CACHERELAY_OPENAI_API_KEY first.")
        aliases.append("openai-chat")
    if allow_ollama:
        if settings.ollama_model is None:
            raise ValueError("Configure OLLAMA_MODEL first.")
        aliases.append("ollama-chat")
    for alias in allow_alias:
        rule = settings.model_routes.get(alias)
        if rule is None or rule.primary not in aliases:
            raise ValueError("Configure the alias and enable its primary provider first.")
        if alias not in aliases:
            aliases.append(alias)
    if len(aliases) > 64:
        raise ValueError("At most 64 aliases per tenant.")
    engine = create_engine(settings)
    try:
        async with async_sessionmaker(engine).begin() as session:
            tenant = Tenant(name=name)
            session.add(tenant)
            await session.flush()
            key, token = issue_key(tenant.id)
            if admin:
                key.role = "admin"
            policy = TenantPolicy(
                tenant_id=tenant.id,
                allowed_models=aliases,
                exact_ttl_seconds=exact_ttl_seconds,
                semantic_workload=WORKLOAD if approve_faq else None,
            )
            session.add_all([policy, key])
        return token
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--allow-openai", action="store_true")
    parser.add_argument("--allow-ollama", action="store_true")
    parser.add_argument("--allow-alias", action="append", default=[])
    parser.add_argument("--exact-ttl-seconds", type=int, default=0, help="0 disables reuse")
    parser.add_argument(
        "--admin", action="store_true", help="Allow tenant cache invalidation and usage reports"
    )
    parser.add_argument("--approve-faq", action="store_true", help=f"Approve {WORKLOAD}")
    args = parser.parse_args()
    try:
        credential = asyncio.run(
            provision(
                Settings(),
                args.name,
                args.allow_openai,
                allow_ollama=args.allow_ollama,
                allow_alias=tuple(args.allow_alias),
                exact_ttl_seconds=args.exact_ttl_seconds,
                admin=args.admin,
                approve_faq=args.approve_faq,
            )
        )
    except ValueError as error:
        parser.error(str(error))
    except Exception:
        parser.error("Provisioning failed. Check the database and migration status.")
    print(credential)
