"""HTTP client for the internal source reader service."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from pydantic import ValidationError

from .reader import PublicSourceRequest, PublicSourceResult, SourceReadError


class HttpSourceReader:
    """Call the reader service that owns the headless browser."""

    def __init__(self, base_url: str, token: str = "") -> None:
        self._url = f"{base_url.rstrip('/')}/read"
        self._token = token

    def __call__(
        self, request: PublicSourceRequest | dict[str, Any]
    ) -> PublicSourceResult:
        try:
            request_model = PublicSourceRequest.model_validate(request)
        except ValidationError as error:
            raise SourceReadError(
                "invalid_request", "source request does not match the contract"
            ) from error
        body = json.dumps(
            request_model.model_dump(mode="json"), ensure_ascii=False
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self._token:
            headers["X-OfferPilot-Reader-Token"] = self._token
        http_request = urllib.request.Request(
            self._url, data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(
                http_request,
                timeout=request_model.timeout_seconds + 20,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            raise _error_from_response(error) from error
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise SourceReadError(
                "reader_unavailable",
                "来源读取服务暂时不可用",
                retryable=True,
            ) from error
        try:
            return PublicSourceResult.model_validate(payload)
        except ValueError as error:
            raise SourceReadError(
                "reader_error", "来源读取服务返回了无效结果"
            ) from error


def _error_from_response(error: urllib.error.HTTPError) -> SourceReadError:
    try:
        payload = json.loads(error.read().decode("utf-8"))
    except (ValueError, OSError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    code = str(payload.get("code") or "reader_error")
    message = str(payload.get("message") or "来源读取服务返回错误")
    retryable = bool(payload.get("retryable", error.code >= 500))
    return SourceReadError(code, message, retryable=retryable)
