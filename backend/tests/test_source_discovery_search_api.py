"""Tests for the Bocha and Serper search adapters against a local HTTP service."""

from __future__ import annotations

import json
import time
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any

import pytest

from backend.config import SourceDiscoverySettings
from backend.sources.discovery.ports import DiscoveryError, DiscoveryQuery
from backend.sources.discovery.search_api import (
    BochaSearchProvider,
    SerperSearchProvider,
    build_search_provider,
)

QUERY = DiscoveryQuery(text="福州大学 2026 推免 通知", source="structured")


@contextmanager
def _search_server(body: Any, received: list[dict[str, Any]]) -> Generator[str]:
    encoded = body if isinstance(body, bytes) else json.dumps(body).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            received.append(
                {
                    "headers": {
                        key.lower(): value for key, value in self.headers.items()
                    },
                    "body": json.loads(self.rfile.read(length)),
                }
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address[:2]
        yield f"http://{host}:{port}/search"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_bocha_parses_web_pages_and_skips_non_http_urls() -> None:
    received: list[dict[str, Any]] = []
    body = {
        "data": {
            "webPages": {
                "value": [
                    {
                        "url": "https://math.fzu.edu.cn/notice/1.html",
                        "name": " 福州大学 2026 推免 通知 ",
                        "snippet": "推荐免试研究生工作安排",
                        "siteName": "福州大学",
                    },
                    {"url": "ftp://math.fzu.edu.cn/file", "name": "忽略"},
                    {"name": "没有链接"},
                    {
                        "url": "https://math.fzu.edu.cn/notice/2.html",
                        "name": "第二条通知",
                    },
                ]
            }
        }
    }
    with _search_server(body, received) as url:
        provider = BochaSearchProvider("secret-key", api_url=url, max_results=10)
        candidates = provider.search(QUERY, limit=4, deadline=time.monotonic() + 5)

    assert [candidate.url for candidate in candidates] == [
        "https://math.fzu.edu.cn/notice/1.html",
        "https://math.fzu.edu.cn/notice/2.html",
    ]
    assert candidates[0].title == "福州大学 2026 推免 通知"
    assert candidates[0].rank == 1
    assert candidates[1].rank == 4
    assert candidates[0].provider == "bocha"
    assert received[0]["headers"]["authorization"] == "Bearer secret-key"
    assert received[0]["body"] == {
        "query": QUERY.text,
        "count": 4,
        "summary": False,
    }


def test_serper_parses_organic_results_and_limits_count() -> None:
    received: list[dict[str, Any]] = []
    body = {
        "organic": [
            {"link": "https://math.fzu.edu.cn/notice/1.html", "title": "通知一"},
            {"link": "https://math.fzu.edu.cn/notice/2.html", "title": "通知二"},
            {"link": "javascript:void(0)", "title": "忽略"},
            {"link": "https://math.fzu.edu.cn/notice/3.html", "title": "通知三"},
        ]
    }
    with _search_server(body, received) as url:
        provider = SerperSearchProvider("secret-key", api_url=url, max_results=2)
        candidates = provider.search(QUERY, limit=10, deadline=time.monotonic() + 5)

    assert len(candidates) == 2
    assert received[0]["headers"]["x-api-key"] == "secret-key"
    assert received[0]["body"]["q"] == QUERY.text
    assert received[0]["body"]["num"] == 2
    assert received[0]["body"]["gl"] == "cn"


def test_invalid_json_raises_structured_error() -> None:
    received: list[dict[str, Any]] = []
    with _search_server(b"not json", received) as url:
        provider = BochaSearchProvider("key", api_url=url)
        with pytest.raises(DiscoveryError) as error:
            provider.search(QUERY, limit=5, deadline=time.monotonic() + 5)
    assert error.value.code == "search_invalid_response"


def test_expired_deadline_raises_timeout_without_calling_service() -> None:
    received: list[dict[str, Any]] = []
    with _search_server({}, received) as url:
        provider = BochaSearchProvider("key", api_url=url)
        with pytest.raises(DiscoveryError) as error:
            provider.search(QUERY, limit=5, deadline=time.monotonic() - 1)
    assert error.value.code == "search_timeout"
    assert not received


def test_build_search_provider_requires_matching_key() -> None:
    assert (
        build_search_provider(SourceDiscoverySettings(search_provider="bocha")) is None
    )
    serper = build_search_provider(
        SourceDiscoverySettings(search_provider="serper", serper_api_key="key")
    )
    assert serper is not None
    assert serper.name == "serper"
    bocha = build_search_provider(
        SourceDiscoverySettings(search_provider="bocha", bocha_api_key="key")
    )
    assert bocha is not None
    assert bocha.name == "bocha"
