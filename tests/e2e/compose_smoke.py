"""Feed this script to Python inside the local Compose gateway container."""

import asyncio
import subprocess
import sys
from collections import Counter
from dataclasses import replace
from uuid import UUID, uuid4

import httpx
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import delete, select, update

from app.cache.identity import epoch_keys
from app.coordination.limiter import bucket_keys
from app.core.config import Settings
from app.core.lifespan import open_resources
from app.db.identity import Authenticator
from app.db.models import Tenant, TenantPolicy, UsageAttempt, UsageRequest
from app.main import create_app


async def counters(client: httpx.AsyncClient, headers: dict[str, str]) -> Counter[str]:
    response = await client.get("/metrics", headers=headers)
    response.raise_for_status()
    values: Counter[str] = Counter()
    for family in text_string_to_metric_families(response.text):
        for sample in family.samples:
            if (
                sample.name == "cacherelay_provider_calls_total"
                and sample.labels["provider"] == "fake"
            ):
                values["calls"] += int(sample.value)
            if sample.name == "cacherelay_cache_errors_total":
                values["error_" + sample.labels["operation"]] += int(sample.value)
    return values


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
                    asyncio.timeout(20),
                ):
                    results = await asyncio.gather(
                        *(
                            endpoint.post(path, headers=headers, json=body)
                            for _ in range(6)
                            for endpoint in [client, local]
                        )
                    )
                    assert sorted(r.status_code for r in results) == [200] * 2 + [429] * 10

                    async with db.sessions.begin() as session:
                        await session.execute(
                            update(TenantPolicy)
                            .where(TenantPolicy.tenant_id == identity.tenant_id)
                            .values(
                                version=3, tenant_burst=150, key_burst=150, exact_ttl_seconds=30
                            )
                        )
                    before = await counters(client, metrics_headers) + await counters(
                        local, metrics_headers
                    )
                    barrier = asyncio.Barrier(100)

                    async def chat(endpoint: httpx.AsyncClient) -> httpx.Response:
                        await barrier.wait()
                        return await endpoint.post(
                            path,
                            headers=headers | {"X-Cache-Mode": "exact"},
                            json=body | {"temperature": 0},
                        )

                    burst = await asyncio.gather(
                        *(chat(endpoint) for _ in range(50) for endpoint in [client, local])
                    )
                    statuses = Counter(r.headers.get("x-cache-status") for r in burst)
                    after = await counters(client, metrics_headers) + await counters(
                        local, metrics_headers
                    )
                    delta = after - before
                    print(f"Two-process burst {dict(statuses)}, counter changes {dict(delta)}")
                    assert all(r.status_code == 200 for r in burst), Counter(
                        r.status_code for r in burst
                    )
                    assert len({r.headers["x-request-id"] for r in burst}) == 100
                    assert len({r.json()["id"] for r in burst}) == 100
                    assert all(r.json()["choices"] == burst[0].json()["choices"] for r in burst)
                    assert delta["calls"] == statuses["MISS"] == 1
                    assert statuses["EXACT_HIT"] + statuses["COALESCED"] == 99
                    invalidated = await client.post(
                        "/v1/cache/invalidate", headers=headers, json={"scope": "tenant"}
                    )
                    assert invalidated.status_code == 204
                    # Wait for both writers before removing the temporary tenant.
                    # A response can precede its commit on the other process.
                    ids = {UUID(r.headers["x-request-id"]) for r in burst}
                    expected = ids | {UUID(invalidated.headers["x-request-id"])}
                    while True:
                        async with db.sessions() as session:
                            rows = (
                                await session.execute(
                                    select(
                                        UsageRequest.request_id, UsageRequest.cache_outcome
                                    ).where(
                                        UsageRequest.tenant_id == identity.tenant_id,
                                        UsageRequest.request_id.in_(expected),
                                    )
                                )
                            ).all()
                            if len(rows) == len(expected):
                                assert (
                                    Counter(outcome for key, outcome in rows if key in ids)
                                    == statuses
                                )
                                attempt = (
                                    await session.scalars(
                                        select(UsageAttempt).where(UsageAttempt.request_id.in_(ids))
                                    )
                                ).one()
                                assert attempt.kind == "generation" and attempt.status == "success"
                                assert attempt.tokens_in == attempt.tokens_out == 1
                                print("PostgreSQL burst: 100 requests, one generation")
                                break
                        await asyncio.sleep(0.05)
        finally:
            async with db.sessions.begin() as session:
                await session.execute(
                    delete(Tenant).where(Tenant.id == identity.tenant_id, Tenant.name == name)
                )
            await db.redis.delete(*bucket_keys(identity))
            await db.redis.delete(*bucket_keys(replace(identity, version=2)))
            await db.redis.delete(*bucket_keys(replace(identity, version=3)))
            await db.redis.delete(*epoch_keys(identity.tenant_id, "fake-chat"))


if __name__ == "__main__":
    tenant_name = f"smoke-{uuid4().hex}"
    credential = subprocess.check_output(
        [sys.executable, "-m", "app.db.provision", "--name", tenant_name, "--admin"],
        timeout=15,
        text=True,
    ).strip()
    asyncio.run(smoke(credential, tenant_name))
    print("Compose gateway HTTP smoke passed.")
