"""Only static, safe messages from this boundary reach the client."""


class GatewayError(Exception):
    def __init__(
        self, status: int, code: str, message: str, *, retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


def unauthorized() -> GatewayError:
    return GatewayError(401, "invalid_api_key", "A valid gateway API key is required.")


def forbidden() -> GatewayError:
    return GatewayError(403, "permission_denied", "Access denied by tenant policy.")


def deadline_exceeded() -> GatewayError:
    return GatewayError(504, "timeout", "Request deadline exceeded.")
