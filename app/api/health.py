from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.lifespan import Resources

router = APIRouter(prefix="/health", tags=["health"])


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "alive"}


@router.get("/ready", responses={503: {"description": "Critical dependency unavailable"}})
async def ready(request: Request) -> JSONResponse:
    resources: Resources = request.app.state.resources
    checks = await resources.checks()
    healthy = all(value == "up" for value in checks.values())
    return JSONResponse(
        {"status": "ready" if healthy else "not_ready", "checks": checks},
        status_code=200 if healthy else 503,
        headers={"Cache-Control": "no-store"},
    )
