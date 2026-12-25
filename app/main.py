from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import gateway, health
from app.core.config import Settings
from app.core.lifespan import open_gateway, open_resources


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        config = settings or Settings()
        async with (
            open_resources(config, identity_only=True) as resources,
            open_gateway(config, resources) as service,
        ):
            application.state.resources = resources
            application.state.gateway = service
            try:
                yield
            finally:
                del application.state.gateway
                del application.state.resources

    application = FastAPI(title="CacheRelay", lifespan=lifespan)
    application.include_router(health.router)
    application.include_router(gateway.router)
    application.include_router(gateway.internal)
    return application


app = create_app()
