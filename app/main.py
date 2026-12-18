from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router
from app.core.config import Settings
from app.core.lifespan import open_resources


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        async with open_resources(settings or Settings()) as resources:
            application.state.resources = resources
            try:
                yield
            finally:
                del application.state.resources

    application = FastAPI(title="CacheRelay", lifespan=lifespan)
    application.include_router(router)
    return application


app = create_app()
