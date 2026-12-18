import asyncio
import json
import time
from collections.abc import Callable, Coroutine
from secrets import compare_digest
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.exceptions import HTTPException
from starlette.types import Message

from app.api.schemas import ChatRequest, Completion, ErrorDetail, ErrorResponse, ModelList
from app.core.errors import GatewayError, deadline_exceeded, unauthorized
from app.gateway.service import Gateway, remaining

MAX_BODY_BYTES = 64 * 1024
ERROR_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    429: "rate_limit_error",
    500: "server_error",
    503: "server_error",
    504: "timeout_error",
}
FIELD_ERRORS = {
    "model": "Supply a model alias of 1 to 64 characters.",
    "messages": "Supply 1 to 64 text messages with system, user or assistant roles.",
    "max_tokens": "max_tokens must be an integer from 1 to 4096.",
    "temperature": "temperature must be a number from 0 to 2.",
    "top_p": "top_p must be greater than 0 and at most 1.",
    "stream": "Streaming is unsupported. Set stream to false.",
}


def error_response(error: GatewayError) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(
            type=ERROR_TYPES[error.status],
            code=error.code,
            message=error.message,
        )
    )
    response = JSONResponse(body.model_dump(), status_code=error.status)
    if error.status == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    if error.retry_after is not None:
        response.headers["Retry-After"] = str(error.retry_after)
    return response


def unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise HTTPException(400)
    return fields


class GatewayRequest(Request):
    async def json(self) -> object:
        # Reject ambiguous fields at every level before Pydantic sees the body.
        return json.loads(await self.body(), object_pairs_hook=unique_fields)


def bounded_request(request: Request) -> Request:
    length = request.headers.get("content-length")
    if length and (not length.isdecimal() or len(length) > 10 or int(length) > MAX_BODY_BYTES):
        raise HTTPException(413)
    remaining = MAX_BODY_BYTES

    async def receive() -> Message:
        nonlocal remaining
        message = await request.receive()
        remaining -= len(message.get("body", b""))
        if remaining < 0:
            raise HTTPException(413)
        return message

    return GatewayRequest(request.scope, receive=receive)


class GatewayRoute(APIRoute):
    """Start the budget before FastAPI reads or validates the request body."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def dispatch(request: Request) -> Response:
            gateway: Gateway = request.app.state.gateway
            start = time.perf_counter()
            deadline = start + gateway.settings.request_timeout_seconds
            request.state.deadline = deadline
            request_id = uuid4().hex
            try:
                if gateway.requests.locked():
                    raise GatewayError(503, "gateway_busy", "Gateway capacity exhausted.")
                async with gateway.requests, asyncio.timeout(remaining(deadline)):
                    with gateway.metrics.inflight.track_inprogress():
                        if request.query_params:
                            raise GatewayError(
                                400, "unsupported_query", "Query settings are unsupported."
                            )
                        if request.headers.getlist("x-cache-mode") not in ([], ["off"]):
                            raise GatewayError(
                                400, "cache_disabled", "Only X-Cache-Mode off is supported."
                            )
                        response = await handler(bounded_request(request))
                        remaining(deadline)
            except RequestValidationError as exc:
                # Validation errors contain raw input and client-chosen field names.
                location = exc.errors()[0]["loc"]
                field = location[1] if len(location) > 1 and isinstance(location[1], str) else ""
                message = FIELD_ERRORS.get(
                    field,
                    "Expected JSON with only model, text messages, max_tokens, "
                    "temperature, top_p and stream=false.",
                )
                response = error_response(GatewayError(400, "invalid_request", message))
            except HTTPException as exc:
                message = "Body exceeds 64 KiB." if exc.status_code == 413 else "Invalid JSON body."
                response = error_response(GatewayError(400, "invalid_request", message))
            except GatewayError as exc:
                response = error_response(exc)
            except TimeoutError:
                response = error_response(deadline_exceeded())
            except asyncio.CancelledError:
                gateway.metrics.record(request_id, self.name, 499, start)
                raise
            except Exception:
                response = error_response(
                    GatewayError(500, "internal_error", "Internal gateway error.")
                )
            response.headers["X-Request-ID"] = request_id
            response.headers["X-Cache-Status"] = "BYPASS"
            response.headers["Cache-Control"] = "no-store"
            gateway.metrics.record(request_id, self.name, response.status_code, start)
            return response

        return dispatch


router = APIRouter(
    prefix="/v1",
    route_class=GatewayRoute,
    responses={
        **{status: {"model": ErrorResponse} for status in ERROR_TYPES},
        # Override FastAPI's implicit 422 validation schema with the common envelope.
        "4XX": {"model": ErrorResponse, "description": "Invalid gateway request"},
    },
)
internal = APIRouter()
Bearer = Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]


def token(request: Request, credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None or len(request.headers.getlist("authorization")) != 1:
        raise unauthorized()
    return credentials.credentials


@router.get("/models")
async def models(request: Request, credentials: Bearer) -> ModelList:
    gateway: Gateway = request.app.state.gateway
    return await gateway.list_models(token(request, credentials), request.state.deadline)


@router.post("/chat/completions")
async def chat(
    request: Request, response: Response, body: ChatRequest, credentials: Bearer
) -> Completion:
    gateway: Gateway = request.app.state.gateway
    completion, provider = await gateway.chat(
        token(request, credentials), body, request.state.deadline
    )
    response.headers["X-Model-Alias"] = body.model
    response.headers["X-Provider"] = provider
    return completion


@internal.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    gateway: Gateway = request.app.state.gateway
    secret = gateway.settings.metrics_token
    if secret is None:
        if not request.client or request.client.host not in {"127.0.0.1", "::1"}:
            return Response(status_code=403)
    else:
        supplied = request.headers.get("authorization", "").encode()
        if len(request.headers.getlist("authorization")) != 1 or not compare_digest(
            supplied, f"Bearer {secret.get_secret_value()}".encode()
        ):
            return Response(status_code=403)
    return Response(generate_latest(gateway.metrics.registry), media_type=CONTENT_TYPE_LATEST)
