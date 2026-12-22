import asyncio
import time
from collections.abc import Callable, Coroutine
from contextlib import suppress
from secrets import compare_digest
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from opentelemetry import trace
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.exceptions import HTTPException
from starlette.types import Message

from app.api.schemas import (
    ChatRequest,
    Completion,
    ErrorDetail,
    ErrorResponse,
    InvalidateModel,
    InvalidateTenant,
    ModelList,
)
from app.core.deadline import deadline_timeout, remaining
from app.core.errors import GatewayError, deadline_exceeded, forbidden, unauthorized
from app.core.json import decode_json
from app.gateway.service import Gateway
from app.telemetry import CacheObservation, request_context
from app.tracing import request_span
from app.usage.events import Event, Recorder, recording
from app.usage.report import Page, Window, report

MAX_BODY_BYTES = 64 * 1024
ERROR_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    429: "rate_limit_error",
    499: "client_disconnected",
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


class GatewayRequest(Request):
    async def json(self) -> object:
        try:
            return decode_json(await self.body())
        except ValueError:
            raise HTTPException(400) from None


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
            request_id = uuid4().hex
            context = request_context.set(request_id)
            try:
                gateway: Gateway = request.app.state.gateway
                with request_span(
                    gateway.tracer, request_id, self.name, request.headers.get("traceparent", "")
                ) as active:
                    event = Event(UUID(request_id), self.name)
                    request.state.started_at = event.created_at
                    recorder = Recorder(event, gateway.settings.usage_prices, gateway.metrics)
                    token_id = recording.set(recorder)
                    start = time.perf_counter()
                    try:
                        response = await handle(request, request_id)
                        event.status = response.status_code
                        event.cache_outcome = response.headers["X-Cache-Status"]
                        return response
                    finally:
                        recording.reset(token_id)
                        event.latency_ms = (time.perf_counter() - start) * 1000
                        if event.status == 499:
                            event.cache_outcome = request.state.cache_observation.status
                        if event.route == "chat" and event.status == 200:
                            gateway.metrics.successful_attempts.inc(recorder.generation_calls)
                            gateway.metrics.successful_chats.inc()
                        if event.tenant_id and gateway.writer:
                            if event.incomplete:
                                gateway.metrics.dropped.labels("capture").inc()
                            else:
                                gateway.writer.submit(event)
                        if active is not None:
                            with suppress(Exception):
                                active.set_attribute("http.response.status_code", event.status)
                                active.set_attribute("cache", event.cache_outcome)
                                if event.status >= 500:
                                    active.set_status(trace.StatusCode.ERROR)
            finally:
                request_context.reset(context)

        async def handle(request: Request, request_id: str) -> Response:
            gateway: Gateway = request.app.state.gateway
            start = time.perf_counter()
            deadline = start + gateway.settings.request_timeout_seconds
            request.state.deadline = deadline
            observation = CacheObservation()
            request.state.cache_observation = observation
            try:
                if gateway.requests.locked():
                    raise GatewayError(503, "gateway_busy", "Gateway capacity exhausted.")
                async with gateway.requests, deadline_timeout(deadline):
                    with gateway.metrics.inflight.track_inprogress():
                        if (
                            len(request.scope["query_string"]) > 512
                            or (self.name != "usage" and request.query_params)
                            or len(request.query_params.multi_items()) != len(request.query_params)
                        ):
                            raise GatewayError(
                                400, "unsupported_query", "Query settings are unsupported."
                            )
                        modes = request.headers.getlist("x-cache-mode")
                        if modes not in ([], ["off"]) and not (
                            self.name == "chat" and modes in (["exact"], ["semantic"])
                        ):
                            raise GatewayError(
                                400, "invalid_cache_mode", "Unsupported or duplicate X-Cache-Mode."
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
                if self.name == "invalidate":
                    message = 'Supply {"scope":"tenant"} or a single model alias in "model".'
                if self.name == "usage":
                    message = "Supply a valid time window, limit and cursor."
                response = error_response(GatewayError(400, "invalid_request", message))
            except HTTPException as exc:
                message = "Body exceeds 64 KiB." if exc.status_code == 413 else "Invalid JSON body."
                response = error_response(GatewayError(400, "invalid_request", message))
            except GatewayError as exc:
                response = error_response(exc)
            except TimeoutError:
                response = error_response(deadline_exceeded())
            except asyncio.CancelledError:
                with suppress(Exception):
                    gateway.metrics.record(request_id, self.name, 499, start, observation.status)
                raise
            except Exception:
                response = error_response(
                    GatewayError(500, "internal_error", "Internal gateway error.")
                )
            response.headers["X-Request-ID"] = request_id
            cache = response.headers.setdefault("X-Cache-Status", observation.status)
            response.headers["Cache-Control"] = "no-store"
            with suppress(Exception):
                gateway.metrics.record(request_id, self.name, response.status_code, start, cache)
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


async def _while_connected[T](request: Request, work: Coroutine[Any, Any, T]) -> T:
    # FastAPI has consumed the complete body. Uvicorn reports peer closure
    # through receive(), without cancelling the handler itself.
    task = asyncio.create_task(work)
    disconnected = False

    async def watch() -> None:
        nonlocal disconnected
        try:
            message = await request.receive()
            if message["type"] != "http.disconnect":
                return
        except OSError:
            pass
        disconnected = True
        if not task.cancelling():
            task.cancel()

    watcher = asyncio.create_task(watch(), name="chat-disconnect")
    try:
        return await task
    except asyncio.CancelledError:
        parent = asyncio.current_task()
        if parent is None or parent.cancelling() or not disconnected:
            raise
        raise GatewayError(499, "client_disconnected", "Client disconnected.") from None
    finally:
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)


@router.post("/chat/completions")
async def chat(
    request: Request,
    response: Response,
    body: ChatRequest,
    credentials: Bearer,
    x_cache_mode: Annotated[Literal["off", "exact", "semantic"], Header()] = "off",
) -> Completion:
    gateway: Gateway = request.app.state.gateway
    work = gateway.chat(
        token(request, credentials),
        body,
        request.state.deadline,
        x_cache_mode,
        request.state.cache_observation,
    )
    completion, provider, status = await _while_connected(request, work)
    response.headers["X-Cache-Status"] = status
    response.headers["X-Model-Alias"] = body.model
    response.headers["X-Provider"] = provider
    return completion


@router.post("/cache/invalidate", status_code=204)
async def invalidate(
    request: Request, body: InvalidateTenant | InvalidateModel, credentials: Bearer
) -> Response:
    gateway: Gateway = request.app.state.gateway
    alias = body.model if isinstance(body, InvalidateModel) else None
    await gateway.invalidate(token(request, credentials), alias, request.state.deadline)
    return Response(status_code=204)


@router.get("/usage")
async def usage(request: Request, credentials: Bearer, window: Annotated[Window, Query()]) -> Page:
    """Tenant-scoped request history with page totals. Reuse start/end for later pages."""
    gateway: Gateway = request.app.state.gateway
    identity = await gateway.authenticate(token(request, credentials))
    if identity.role != "admin":
        raise forbidden()
    await gateway.admit(identity)
    try:
        start, end, before = window.bounds(request.state.started_at)
    except (ValueError, OverflowError):
        raise GatewayError(
            400, "invalid_window", "Use a valid cursor and at most 31 days."
        ) from None
    try:
        if gateway.repository is None:
            raise RuntimeError
        async with asyncio.timeout(min(2, remaining(request.state.deadline))):
            rows = await gateway.repository.page(
                identity.tenant_id, start, end, window.limit, before
            )
    except Exception:
        raise GatewayError(503, "usage_unavailable", "Usage unavailable.") from None
    return report(rows, start, end, window.limit)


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
    try:
        return Response(generate_latest(gateway.metrics.registry), media_type=CONTENT_TYPE_LATEST)
    except Exception:
        return Response(status_code=503)
