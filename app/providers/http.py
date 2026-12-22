"""Shared single-attempt, bounded HTTP transport for text providers."""

import asyncio
import logging
import re
import time
from collections.abc import Coroutine
from contextvars import ContextVar
from datetime import UTC
from email.utils import parsedate_to_datetime
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any

import httpx

from app.core.deadline import check_dispatch_deadline
from app.core.json import decode_json
from app.providers.base import Failure, ProviderRejected, ProviderUnavailable
from app.tracing import headers as trace_headers

MAX_RESPONSE_BYTES = 512 * 1024
CLOSE_TIMEOUT = 0.1
_ASCTIME = re.compile(
    r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun) (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
    r"(?: [1-9]|[0-3][0-9]) [0-9]{2}:[0-9]{2}:[0-9]{2} [0-9]{4}"
)
_provider_io: ContextVar[bool] = ContextVar("provider_io", default=False)


def _outside_provider_io(record: logging.LogRecord) -> bool:
    return not _provider_io.get()


# HTTPX logs the remote reason phrase before returning the response. HTTPcore
# debug traces also include response headers. Keep unrelated client logs intact.
for _name in ("httpx", "httpcore.connection", "httpcore.http11", "httpcore.http2"):
    logging.getLogger(_name).addFilter(_outside_provider_io)


def retry_after(value: str | None) -> float | None:
    if not value:
        return None
    if value.isascii() and value.isdecimal():
        return float(value)
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            # Only the HTTP asctime form omits the UTC designator.
            if not _ASCTIME.fullmatch(value):
                return None
            date = date.replace(tzinfo=UTC)
        return max(0.0, date.timestamp() - time.time())
    except (ValueError, TypeError, OverflowError, OSError):
        pass
    return None


async def _transport_task[T](work: Coroutine[Any, Any, T], *, closing: bool = False) -> T:
    # HTTPcore may already be returning a connection while unwinding a read.
    # Forward cancellation once to I/O, never to an in-progress close. Join
    # before releasing the router permit, even on a second disconnect/timer.
    task = asyncio.create_task(work)
    cancelled = False
    while not task.done():
        try:
            await asyncio.wait((task,))
        except asyncio.CancelledError:
            if not cancelled and not closing:
                task.cancel()
            cancelled = True
    if cancelled:
        if not task.cancelled():
            task.exception()
        raise asyncio.CancelledError
    return task.result()


async def _close(response: httpx.Response) -> None:
    async with asyncio.timeout(CLOSE_TIMEOUT):
        await response.aclose()


def _validate_text(raw: object) -> None:
    # Check before normalization discards provider-specific fields. Allow
    # harmless metadata and empty optional fields in either chat envelope.
    if not isinstance(raw, dict):
        raise ProviderUnavailable
    choices = raw.get("choices", [])
    if not isinstance(choices, list) or len(choices) > 1:
        raise ProviderUnavailable
    for part in (raw, *choices):
        if not isinstance(part, dict) or part.get("error") is not None:
            raise ProviderUnavailable
        message = part.get("message")
        if isinstance(message, dict) and (
            any(message.get(k) is not None for k in ("error", "function_call", "refusal", "audio"))
            or message.get("tool_calls") not in (None, [])
            or message.get("images") not in (None, [])
        ):
            raise ProviderUnavailable


class HTTPProvider:
    def __init__(self, client: httpx.AsyncClient, model: str) -> None:
        # Reuse connections across tenants without persisting upstream sessions.
        client.cookies = CookieJar(policy=DefaultCookiePolicy(allowed_domains=()))
        self.client = client
        self.model = model

    async def post(
        self, url: str, payload: dict[str, object], headers: dict[str, str] | None = None
    ) -> object:
        owner = asyncio.current_task()
        assert owner is not None
        return await _transport_task(self._exchange(url, payload, headers, owner))

    async def _exchange(
        self,
        url: str,
        payload: dict[str, object],
        headers: dict[str, str] | None,
        owner: asyncio.Task[Any],
    ) -> object:
        context = _provider_io.set(True)
        received_headers = False
        try:
            request = self.client.build_request(
                "POST",
                url,
                json=payload,
                headers={"Accept-Encoding": "identity", **trace_headers(), **(headers or {})},
            )
            if owner.cancelling():
                raise asyncio.CancelledError
            check_dispatch_deadline()
            response = await self.client.send(request, stream=True, follow_redirects=False)
            received_headers = True
            try:
                status = response.status_code
                if status in (400, 413, 422):
                    raise ProviderRejected
                if status in (401, 403):
                    raise ProviderUnavailable(Failure.AUTH)
                if status == 429:
                    raise ProviderUnavailable(
                        Failure.RATE_LIMIT, retry_after(response.headers.get("retry-after"))
                    )
                if status in (408, 504):
                    raise TimeoutError
                if 500 <= status < 600:
                    # Even a 502/503 can come from a proxy after upstream execution.
                    raise ProviderUnavailable(Failure.SERVER)
                if (
                    status != 200
                    or response.headers.get("content-encoding", "identity") != "identity"
                ):
                    raise ProviderUnavailable
                body = bytearray()
                # Identity encoding only. aiter_bytes() closes at EOF in the
                # reader task, which can be cancelled halfway through close.
                assert isinstance(response.stream, httpx.AsyncByteStream)
                async for chunk in response.stream:
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise ProviderUnavailable
                    body.extend(chunk)
            finally:
                await _transport_task(_close(response), closing=True)
            raw = decode_json(body)
            _validate_text(raw)
            return raw
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            if received_headers:
                raise ProviderUnavailable(Failure.AMBIGUOUS) from None
            raise ProviderUnavailable(Failure.CONNECT) from None
        except httpx.TimeoutException:
            raise TimeoutError from None
        except (httpx.HTTPError, ValueError):
            raise ProviderUnavailable(Failure.AMBIGUOUS) from None
        finally:
            _provider_io.reset(context)
