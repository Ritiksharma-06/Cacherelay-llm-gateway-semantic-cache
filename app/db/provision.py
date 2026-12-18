"""Provision a new tenant. Run as a CLI and capture stdout privately."""

import argparse
import asyncio

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import Settings
from app.db.identity import issue_key
from app.db.models import Tenant, TenantPolicy
from app.db.postgres import create_engine


async def provision(settings: Settings, name: str, allow_openai: bool) -> str:
    if not name.strip() or len(name) > 128:
        raise ValueError("Enter a tenant name of 1 to 128 characters.")
    aliases = ["fake-chat"]
    if allow_openai:
        if settings.cacherelay_openai_api_key is None:
            raise ValueError("Configure CACHERELAY_OPENAI_API_KEY first.")
        aliases.append("openai-chat")
    engine = create_engine(settings)
    try:
        async with async_sessionmaker(engine).begin() as session:
            tenant = Tenant(name=name)
            session.add(tenant)
            await session.flush()
            key, token = issue_key(tenant.id)
            session.add_all([TenantPolicy(tenant_id=tenant.id, allowed_models=aliases), key])
        return token
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--allow-openai", action="store_true")
    args = parser.parse_args()
    try:
        credential = asyncio.run(provision(Settings(), args.name, args.allow_openai))
    except ValueError as error:
        parser.error(str(error))
    except Exception:
        parser.error("Provisioning failed. Check the database and migration status.")
    print(credential)
