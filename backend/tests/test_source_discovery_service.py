"""Integration tests for keyword discovery runs against a real database."""

from __future__ import annotations

import gzip
import json
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.config import Settings, SourceDiscoverySettings
from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.runtime_config import RuntimeConfig
from backend.schemas import SourceDiscoveryCreate
from backend.security import hash_password
from backend.services.source_refresh import SourceRefreshService
from backend.sources import PublicSourceResult, parse_public_html
from backend.sources.discovery.scoring import canonical_url
from backend.sources.discovery.service import DiscoveryService

SOURCE_URL = "https://math.fzu.edu.cn/info/1171/10393.htm"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "sources"
NOTICE_HTML = FIXTURES / "fzu_notice.html.gz"
FETCHED_AT = datetime.fromisoformat("2026-09-09T01:00:00+00:00")
USER_ID = UUID("00000000-0000-7000-8000-000000000001")
WORKSPACE_ID = UUID("00000000-0000-7000-8000-000000000002")
DEMO_EMAIL = "demo@example.com"
OTHER_EMAIL = "other@example.com"
OTHER_PASSWORD = "other" + "-password-2026"
BOCHA_KEY = "test" + "-key"


def _current_user(
    *,
    user_id: UUID = USER_ID,
    workspace_id: UUID = WORKSPACE_ID,
    email: str = DEMO_EMAIL,
    display_name: str = "演示用户",
) -> CurrentUser:
    stamp = datetime(2026, 9, 9, tzinfo=UTC)
    return CurrentUser(
        user_id=user_id,
        workspace_id=workspace_id,
        email=email,
        display_name=display_name,
        account_type="applicant",
        status="active",
        created_at=stamp,
        updated_at=stamp,
        deleted_at=None,
        avatar_version=None,
        session_id=UUID(int=0),
        session_expires_at=stamp + timedelta(days=1),
        remember=False,
    )


def _reader(request: dict[str, Any]) -> PublicSourceResult:
    return parse_public_html(
        gzip.decompress(NOTICE_HTML.read_bytes()),
        content_type="text/html; charset=UTF-8",
        final_url=str(request["url"]),
        request=request,
        fetched_at=FETCHED_AT,
    )


def _search_payload(url: str = SOURCE_URL) -> dict[str, Any]:
    return {
        "data": {
            "webPages": {
                "value": [
                    {
                        "url": url,
                        "name": "福州大学数学与统计学院2026年推免通知",
                        "snippet": "推荐免试研究生工作安排",
                        "siteName": "福州大学",
                    }
                ]
            }
        }
    }


@contextmanager
def _search_server(body: dict[str, Any]) -> Generator[str]:
    encoded = json.dumps(body).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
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


def _service(
    app: FastAPI, database_url: str, search_url: str, clock: Any, reader: Any = _reader
) -> DiscoveryService:
    settings = Settings(
        database_url=database_url,
        source_discovery=SourceDiscoverySettings(
            search_provider="bocha",
            bocha_api_key=BOCHA_KEY,
            search_api_url=search_url,
            search_timeout_seconds=5.0,
            search_max_results=10,
            crawler_enabled=False,
        ),
    )
    return DiscoveryService(
        RuntimeConfig(settings),
        app.state.session_factory,
        clock,
        reader=reader,
    )


def _create_matter(client: TestClient) -> UUID:
    response = client.post(
        "/api/v1/matters",
        json={
            "goal": "准备推免申请",
            "type_code": "pre_recommend",
            "scope_year": 2026,
            "scope_attrs": {
                "school": "福州大学",
                "college": "数学与统计学院",
            },
        },
    )
    assert response.status_code == 201, response.text
    return UUID(response.json()["matter"]["id"])


def _start_run(
    service: DiscoveryService,
    app: FastAPI,
    matter_id: UUID,
    user: CurrentUser,
    *,
    operation_id: str | None = None,
) -> UUID:
    with app.state.session_factory() as session:
        run = service.request(
            session,
            user,
            matter_id,
            SourceDiscoveryCreate(operation_id=operation_id, keywords=["计算机学院"]),
        )
    return UUID(run["id"])


def test_discovery_registers_official_source_and_records_items(
    client: TestClient,
    app: FastAPI,
    clock: Any,
    database_urls: tuple[str, str],
) -> None:
    app_url, _ = database_urls
    matter_id = _create_matter(client)
    user = _current_user()

    with _search_server(_search_payload()) as search_url:
        service = _service(app, app_url, search_url, clock)
        run_id = _start_run(service, app, matter_id, user, operation_id="op-flow")
        outcome = service.execute(run_id, user)

        assert outcome.status == "succeeded"
        assert outcome.stats["registered"] == 1
        assert len(outcome.registered_source_ids) == 1

        run, items = service.detail(run_id, user)
        assert run["status"] == "succeeded"
        assert run["provider"] == "bocha"
        assert run["queries"]
        assert len(items) == 1
        assert items[0]["decision"] == "registered"
        assert items[0]["score"] >= 6
        assert items[0]["source_id"] is not None
        assert items[0]["snapshot_id"] is not None

        sources = client.get(f"/api/v1/matters/{matter_id}/sources")
        assert sources.status_code == 200, sources.text
        registered = sources.json()["sources"]
        assert len(registered) == 1
        assert registered[0]["origin"] == "search_api"
        assert registered[0]["auto_check_status"] == "pending"
        assert registered[0]["url"].rstrip("/") == SOURCE_URL

        snapshot = registered[0]["snapshots"][0]
        assert snapshot["is_current"] is True
        assert snapshot["fragments"]


def test_repeated_discovery_links_existing_source_as_duplicate(
    client: TestClient,
    app: FastAPI,
    clock: Any,
    database_urls: tuple[str, str],
) -> None:
    app_url, _ = database_urls
    matter_id = _create_matter(client)
    user = _current_user()

    with _search_server(_search_payload()) as search_url:
        service = _service(app, app_url, search_url, clock)
        first = _start_run(service, app, matter_id, user)
        assert service.execute(first, user).status == "succeeded"

        second = _start_run(service, app, matter_id, user)
        outcome = service.execute(second, user)

    assert outcome.status == "succeeded"
    assert outcome.registered_source_ids == ()
    assert outcome.stats["duplicate"] == 1
    _, items = service.detail(second, user)
    assert [item["decision"] for item in items] == ["duplicate"]
    assert items[0]["source_id"] is not None


def test_agent_run_excludes_urls_already_read(
    client: TestClient,
    app: FastAPI,
    clock: Any,
    database_urls: tuple[str, str],
) -> None:
    app_url, _ = database_urls
    matter_id = _create_matter(client)
    user = _current_user()

    with _search_server(_search_payload()) as search_url:
        service = _service(app, app_url, search_url, clock)
        outcome = service.run_for_agent(
            matter_id,
            user,
            keywords=(),
            operation_id="agent-op",
            exclude_urls=frozenset({canonical_url(SOURCE_URL)}),
        )

    assert outcome.status == "succeeded"
    assert outcome.registered_source_ids == ()
    assert outcome.stats["candidates"] == 1
    _, items = service.detail(outcome.run_id, user)
    assert items == []


def test_discovery_request_is_rate_limited_and_operation_is_idempotent(
    client: TestClient,
    app: FastAPI,
    clock: Any,
    database_urls: tuple[str, str],
) -> None:
    app_url, _ = database_urls
    matter_id = _create_matter(client)
    user = _current_user()

    with _search_server(_search_payload()) as search_url:
        service = _service(app, app_url, search_url, clock)
        first = _start_run(service, app, matter_id, user, operation_id="same-op")
        second = _start_run(service, app, matter_id, user, operation_id="same-op")
        assert first == second
        service.fail(first, user, code="test", message="test")

        for _ in range(2):
            run_id = _start_run(service, app, matter_id, user)
            service.fail(run_id, user, code="test", message="test")

        try:
            _start_run(service, app, matter_id, user)
        except ApiError as error:
            assert error.status_code == 429
            assert error.code == "discovery_rate_limited"
        else:
            raise AssertionError("expected discovery_rate_limited")


def test_discovery_run_is_isolated_by_workspace(
    client: TestClient,
    app: FastAPI,
    clock: Any,
    admin: psycopg.Connection,
    database_urls: tuple[str, str],
) -> None:
    app_url, _ = database_urls
    matter_id = _create_matter(client)
    user = _current_user()

    other_user_id = uuid4()
    other_workspace_id = uuid4()
    admin.execute(
        """
        INSERT INTO core.app_user
            (id, email, display_name, password_hash, account_type, status)
        VALUES (%s, %s, '其他用户', %s, 'applicant', 'active')
        """,
        (other_user_id, OTHER_EMAIL, hash_password(OTHER_PASSWORD)),
    )
    admin.execute(
        "INSERT INTO core.workspace (id, owner_id) VALUES (%s, %s)",
        (other_workspace_id, other_user_id),
    )
    other_user = _current_user(
        user_id=other_user_id,
        workspace_id=other_workspace_id,
        email=OTHER_EMAIL,
        display_name="其他用户",
    )

    with _search_server(_search_payload()) as search_url:
        service = _service(app, app_url, search_url, clock)
        run_id = _start_run(service, app, matter_id, user)

        for action in (
            lambda: service.detail(run_id, other_user),
            lambda: service.list_runs(matter_id, other_user),
        ):
            try:
                action()
            except ApiError as error:
                assert error.status_code == 404
            else:
                raise AssertionError("expected 404 for another workspace")

    other_matter = _create_matter(client)
    response = client.get(f"/api/v1/matters/{other_matter}/source-discoveries/{run_id}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "discovery_run_not_found"


def _updated_reader(fetched_at: datetime) -> Any:
    def read(request: dict[str, Any]) -> PublicSourceResult:
        body = gzip.decompress(NOTICE_HTML.read_bytes()).replace(
            b"</body>", "<p>更新后的通知内容</p></body>".encode()
        )
        return parse_public_html(
            body,
            content_type="text/html; charset=UTF-8",
            final_url=str(request["url"]),
            request=request,
            fetched_at=fetched_at,
        )

    return read


def _refresh(client: TestClient, matter_id: UUID) -> list[dict[str, Any]]:
    response = client.get(f"/api/v1/matters/{matter_id}/sources")
    assert response.status_code == 200, response.text
    return response.json()["sources"][0]["snapshots"]


def test_refresh_makes_changed_content_the_current_snapshot(
    client: TestClient,
    app: FastAPI,
    clock: Any,
    database_urls: tuple[str, str],
) -> None:
    app_url, _ = database_urls
    matter_id = _create_matter(client)
    user = _current_user()

    with _search_server(_search_payload()) as search_url:
        discovery = _service(app, app_url, search_url, clock)
        discovery.execute(_start_run(discovery, app, matter_id, user), user)

    refresh = SourceRefreshService(
        app.state.session_factory,
        clock,
        reader=_updated_reader(FETCHED_AT + timedelta(days=1)),
    )
    outcome = refresh.run_batch(
        SourceDiscoverySettings(patrol_refresh_interval_seconds=0, patrol_batch_size=10)
    )

    assert outcome.status == "succeeded"
    assert outcome.stats["updated"] == 1
    snapshots = _refresh(client, matter_id)
    current = [snapshot for snapshot in snapshots if snapshot["is_current"]]
    assert len(current) == 1
    assert "更新后的通知内容" in current[0]["text"]
    assert len(snapshots) == 2


def test_refresh_keeps_newer_current_snapshot_for_older_content(
    client: TestClient,
    app: FastAPI,
    clock: Any,
    database_urls: tuple[str, str],
) -> None:
    app_url, _ = database_urls
    matter_id = _create_matter(client)
    user = _current_user()

    with _search_server(_search_payload()) as search_url:
        discovery = _service(app, app_url, search_url, clock)
        discovery.execute(_start_run(discovery, app, matter_id, user), user)

    original = next(
        snapshot for snapshot in _refresh(client, matter_id) if snapshot["is_current"]
    )
    refresh = SourceRefreshService(
        app.state.session_factory,
        clock,
        reader=_updated_reader(FETCHED_AT - timedelta(days=1)),
    )
    outcome = refresh.run_batch(
        SourceDiscoverySettings(patrol_refresh_interval_seconds=0, patrol_batch_size=10)
    )

    assert outcome.stats["updated"] == 1
    snapshots = _refresh(client, matter_id)
    current = [snapshot for snapshot in snapshots if snapshot["is_current"]]
    assert [snapshot["id"] for snapshot in current] == [original["id"]]
    historical = [snapshot for snapshot in snapshots if not snapshot["is_current"]]
    assert any("更新后的通知内容" in snapshot["text"] for snapshot in historical)


def test_patrol_toggle_updates_matter_overview(client: TestClient) -> None:
    matter_id = _create_matter(client)

    enabled = client.put(f"/api/v1/matters/{matter_id}/patrol", json={"enabled": True})
    assert enabled.status_code == 200, enabled.text
    assert enabled.json() == {"enabled": True}

    overview = client.get(f"/api/v1/matters/{matter_id}")
    assert overview.status_code == 200, overview.text
    assert overview.json()["matter"]["patrol_enabled"] is True

    disabled = client.put(
        f"/api/v1/matters/{matter_id}/patrol", json={"enabled": False}
    )
    assert disabled.json() == {"enabled": False}
    assert (
        client.get(f"/api/v1/matters/{matter_id}").json()["matter"]["patrol_enabled"]
        is False
    )
