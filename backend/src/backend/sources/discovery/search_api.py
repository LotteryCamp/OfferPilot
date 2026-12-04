"""Search service adapters for Bocha and Serper."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

from backend.config import SourceDiscoverySettings
from backend.sources.discovery.ports import (
    DiscoveredCandidate,
    DiscoveryError,
    DiscoveryQuery,
)

BOCHA_URL = "https://api.bochaai.com/v1/web-search"
SERPER_URL = "https://google.serper.dev/search"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class BochaSearchProvider:
    name = "bocha"

    def __init__(
        self,
        api_key: str,
        *,
        api_url: str = "",
        timeout_seconds: float = 15.0,
        max_results: int = 10,
    ) -> None:
        self._api_key = api_key
        self._api_url = api_url or BOCHA_URL
        self._timeout_seconds = timeout_seconds
        self._max_results = max_results

    def search(
        self,
        query: DiscoveryQuery,
        *,
        limit: int,
        deadline: float,
    ) -> list[DiscoveredCandidate]:
        count = min(limit, self._max_results)
        payload = {"query": query.text, "count": count, "summary": False}
        data = _post_json(
            self._api_url,
            payload,
            headers={"Authorization": f"Bearer {self._api_key}"},
            timeout=_timeout(deadline, self._timeout_seconds),
        )
        values = (
            data.get("data", {}).get("webPages", {}).get("value", [])
            if isinstance(data, dict)
            else []
        )
        candidates: list[DiscoveredCandidate] = []
        if not isinstance(values, list):
            return candidates
        for rank, item in enumerate(values[:count], start=1):
            if not isinstance(item, dict):
                continue
            url = _text(item.get("url"))
            if not _http_url(url):
                continue
            candidates.append(
                DiscoveredCandidate(
                    provider="bocha",
                    rank=rank,
                    url=url,
                    title=_text(item.get("name"))[:500],
                    snippet=_text(item.get("snippet"))[:2000],
                    site_name=_text(item.get("siteName"))[:200],
                )
            )
        return candidates


class SerperSearchProvider:
    name = "serper"

    def __init__(
        self,
        api_key: str,
        *,
        api_url: str = "",
        timeout_seconds: float = 15.0,
        max_results: int = 10,
    ) -> None:
        self._api_key = api_key
        self._api_url = api_url or SERPER_URL
        self._timeout_seconds = timeout_seconds
        self._max_results = max_results

    def search(
        self,
        query: DiscoveryQuery,
        *,
        limit: int,
        deadline: float,
    ) -> list[DiscoveredCandidate]:
        count = min(limit, self._max_results)
        payload = {"q": query.text, "num": count, "gl": "cn", "hl": "zh-cn"}
        data = _post_json(
            self._api_url,
            payload,
            headers={"X-API-KEY": self._api_key},
            timeout=_timeout(deadline, self._timeout_seconds),
        )
        values = data.get("organic", []) if isinstance(data, dict) else []
        candidates: list[DiscoveredCandidate] = []
        if not isinstance(values, list):
            return candidates
        for rank, item in enumerate(values[:count], start=1):
            if not isinstance(item, dict):
                continue
            url = _text(item.get("link"))
            if not _http_url(url):
                continue
            candidates.append(
                DiscoveredCandidate(
                    provider="serper",
                    rank=rank,
                    url=url,
                    title=_text(item.get("title"))[:500],
                    snippet=_text(item.get("snippet"))[:2000],
                    site_name="",
                )
            )
        return candidates


def build_search_provider(
    config: SourceDiscoverySettings,
) -> BochaSearchProvider | SerperSearchProvider | None:
    if not config.search_provider:
        return None
    common = {
        "api_url": config.search_api_url,
        "timeout_seconds": config.search_timeout_seconds,
        "max_results": config.search_max_results,
    }
    if config.search_provider == "bocha":
        if not config.bocha_api_key:
            return None
        return BochaSearchProvider(config.bocha_api_key, **common)
    if config.search_provider == "serper":
        if not config.serper_api_key:
            return None
        return SerperSearchProvider(config.serper_api_key, **common)
    return None


def _post_json(
    url: str,
    payload: dict[str, Any],
    *,
    headers: dict[str, str],
    timeout: float,
) -> Any:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "OfferPilot/0.1",
            **headers,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(_MAX_RESPONSE_BYTES + 1)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise DiscoveryError("search_network_error", "搜索服务暂时无法访问") from error
    if len(raw) > _MAX_RESPONSE_BYTES:
        raise DiscoveryError("search_response_too_large", "搜索服务响应超过大小限制")
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise DiscoveryError(
            "search_invalid_response", "搜索服务响应无法解析"
        ) from error


def _timeout(deadline: float, configured: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DiscoveryError("search_timeout", "搜索服务请求已超过运行时限")
    return max(0.1, min(configured, remaining))


def _text(value: object) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _http_url(value: str) -> bool:
    lowered = value.lower()
    return lowered.startswith(("http://", "https://"))
