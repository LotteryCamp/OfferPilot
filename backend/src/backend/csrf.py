"""Origin validation for cookie-authenticated state-changing requests."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from starlette.responses import JSONResponse, Response

from backend.config import normalize_origin
from backend.errors import error_payload

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def install_csrf_protection(app: FastAPI, allowed_origins: Iterable[str]) -> None:
    trusted_origins = _normalize_origins(allowed_origins)

    @app.middleware("http")
    async def reject_untrusted_origin(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.method in UNSAFE_METHODS and not _origin_is_trusted(
            request, trusted_origins
        ):
            return JSONResponse(
                status_code=403,
                content=error_payload(
                    "csrf_origin_rejected",
                    "请求来源未通过校验",
                    next_step="从受信任的站点重新发起请求",
                ),
            )
        return await call_next(request)


def _normalize_origins(values: Iterable[str]) -> frozenset[str]:
    origins: set[str] = set()
    for value in values:
        normalized = normalize_origin(value)
        if normalized is None:
            raise RuntimeError(f"invalid allowed origin: {value}")
        origins.add(normalized)
    return frozenset(origins)


def _origin_is_trusted(request: Request, trusted_origins: frozenset[str]) -> bool:
    origin = _request_origin(request)
    if origin is None:
        return False
    if trusted_origins:
        return origin in trusted_origins
    same_origin = _request_same_origin(request)
    return same_origin is not None and origin == same_origin


def _request_origin(request: Request) -> str | None:
    origin = request.headers.get("origin")
    if origin is not None:
        return normalize_origin(origin)
    referer = request.headers.get("referer")
    if referer is not None:
        return _referer_origin(referer)
    return None


def _referer_origin(referer: str) -> str | None:
    try:
        parts = urlsplit(referer.strip())
    except ValueError:
        return None
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return None
    return normalize_origin(f"{parts.scheme}://{parts.netloc}")


def _request_same_origin(request: Request) -> str | None:
    host = request.headers.get("host")
    if not host:
        return None
    return normalize_origin(f"{request.url.scheme}://{host}")
