"""Feed this script to Python inside the local Compose gateway container."""

import asyncio
import subprocess
import sys
from dataclasses import replace
from uuid import uuid4

import httpx
from sqlalchemy import delete, update

from app.coordination.limiter import bucket_keys
from app.core.config import Settings
from app.core.lifespan import open_resources
from app.db.identity import Authenticator
from app.db.models import Tenant, TenantPolicy
from app.main import create_app


async def smoke(token: str, name: str) -> None:
    settings = Settings()
    async with open_resources(settings) as db:
        identity = await Authenticator(db.sessions).authenticate(token)
        try:
            async with httpx.AsyncClient(
                base_url="http://127.0.0.1:8000",
                timeout=5,
                trust_env=False,
            ) as client:
                path = "/v1/chat/completions"
                headers = {"Authorization": f"Bearer {token}"}
                assert (await client.get("/health/ready")).status_code == 200
                assert (await client.get("/v1/models")).status_code == 401
                models = await client.get("/v1/models", headers=headers)
                assert [m["id"] for m in models.json()["data"]] == ["fake-chat"]
                body = {
                    "model": "fake-chat",
                    "messages": [{"role": "user", "content": "phase1-private-prompt-marker"}],
                }
                first = await client.post(path, headers=headers, json=body)
                second = await client.post(path, headers=headers, json=body)
                assert first.status_code == second.status_code == 200
                assert first.headers["x-request-id"] != second.headers["x-request-id"]
                assert (
                    first.headers["x-cache-status"] == second.headers["x-cache-status"] == "BYPASS"
                )
                assert first.json()["choices"] == second.json()["choices"]
                assert first.json()["id"] != second.json()["id"]
                invalid = await client.post(path, headers=headers, json=body | {"stream": True})
                assert invalid.status_code == 400
                metrics_headers = {}
                if settings.metrics_token:
                    metrics_headers["Authorization"] = (
                        "Bearer " + settings.metrics_token.get_secret_value()
                    )
                metrics = await client.get("/metrics", headers=metrics_headers)
                assert metrics.status_code == 200
                assert "cacherelay_provider_calls_total" in metrics.text
                assert (
                    token not in metrics.text and "phase1-private-prompt-marker" not in metrics.text
                )

                # The running Uvicorn process and this separate Python process
                # must see the same quota after a policy change.
                async with db.sessions.begin() as session:
                    await session.execute(
                        update(TenantPolicy)
                        .where(TenantPolicy.tenant_id == identity.tenant_id)
                        .values(version=2, tenant_burst=2, tenant_rpm=1, key_rpm=1)
                    )
                replica = create_app(settings)
                async with (
                    replica.router.lifespan_context(replica),
                    httpx.AsyncClient(
                        transport=httpx.ASGITransport(app=replica), base_url="http://test"
                    ) as local,
                    asyncio.timeout(10),
                ):
                    results = await asyncio.gather(
                        *(
                            endpoint.post(path, headers=headers, json=body)
                            for _ in range(6)
                            for endpoint in [client, local]
                        )
                    )
                    assert sorted(r.status_code for r in results) == [200] * 2 + [429] * 10
        finally:
            async with db.sessions.begin() as session:
                await session.execute(
                    delete(Tenant).where(Tenant.id == identity.tenant_id, Tenant.name == name)
                )
            await db.redis.delete(*bucket_keys(identity))
            await db.redis.delete(*bucket_keys(replace(identity, version=2)))


if __name__ == "__main__":
    tenant_name = f"smoke-{uuid4().hex}"
    credential = subprocess.check_output(
        [sys.executable, "-m", "app.db.provision", "--name", tenant_name], timeout=15, text=True
    ).strip()
    asyncio.run(smoke(credential, tenant_name))
    print("Compose gateway HTTP smoke passed.")
