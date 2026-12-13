"""One error shape for the whole API: {"detail": "<short message>", "code": "<stable code>"}.

Expected errors (HTTPException, ApiError) keep their message and get a code. Anything else, such as
a Gemini failure, is logged in full on the server and answered with a fixed, friendly message, so
internal text and API messages never reach the browser.

Unexpected errors are caught by ErrorShieldMiddleware, which sits inside CORSMiddleware. A plain
`@app.exception_handler(Exception)` would not do: Starlette runs that handler in its outermost
middleware, outside CORS, so the browser would get no CORS headers and could only say "Failed to fetch".
"""

import asyncio
import logging

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger("brokenomore.errors")

MESSAGE_SERVER = "Something went wrong on our side. Please try again."
MESSAGE_BUSY = "The AI is busy right now. Try again in a few seconds."

# Codes for errors raised without one, by status
_DEFAULT_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "rate_limited",
}


class ApiError(HTTPException):
    """An HTTPException with a stable machine-readable code (e.g. "question_limit")."""

    def __init__(self, status_code: int, detail: str, code: str) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.code = code


def _causes(exc: BaseException):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def classify(exc: BaseException) -> tuple[int, str, str]:
    """(status, code, message) for an unexpected error. The message is fixed text, never the
    error's own."""
    try:
        from google.genai import errors as genai_errors
    except Exception:  # pragma: no cover - the SDK is a hard dependency
        genai_errors = None

    for e in _causes(exc):
        if genai_errors is not None and isinstance(e, genai_errors.APIError):
            if getattr(e, "code", None) == 429:
                return 429, "rate_limited", MESSAGE_BUSY
            return 503, "model_unavailable", MESSAGE_SERVER
        if isinstance(e, (asyncio.TimeoutError, TimeoutError)) or type(e).__name__.endswith("Timeout"):
            return 504, "timeout", MESSAGE_SERVER
    return 500, "server_error", MESSAGE_SERVER


def error_body(detail, code: str) -> dict:
    return {"detail": detail, "code": code}


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = getattr(exc, "code", None) or _DEFAULT_CODES.get(exc.status_code, "error")
    return JSONResponse(
        error_body(exc.detail, code), status_code=exc.status_code, headers=getattr(exc, "headers", None)
    )


class ErrorShieldMiddleware:
    """Turns any unhandled exception into a JSON error response from inside the CORS middleware."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exc:
            if started:  # the response is already going out; nothing sensible to send
                raise
            status, code, message = classify(exc)
            logger.error(
                "Unhandled error on %s %s", scope.get("method"), scope.get("path"), exc_info=exc
            )
            await JSONResponse(error_body(message, code), status_code=status)(scope, receive, send)
