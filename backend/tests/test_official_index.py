"""Contract, fetch, and merge tests for the central official-site index."""

from __future__ import annotations

import json
import threading
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from pydantic import ValidationError
from sqlalchemy import insert, select, update

from backend.errors import ApiError
from backend.identity import CurrentUser
from backend.services.common import iso
from backend.services.official_index import (
    IndexDocument,
    fetch_document,
    sync_official_index,
    sync_status,
)
from backend.sources.discovery.crawler import _school_matches
from backend.sources.discovery.queries import build_context, build_queries
from backend.tables import official_index_sync, official_site, official_site_entry

NOW = datetime(2026, 12, 4, 9, 0, tzinfo=UTC)


class _IndexHandler(BaseHTTPRequestHandler):
    body = b"{}"
    content_type = "application/json"
    status = 200

    def do_GET(self) -> None:
        self.send_response(self.status)
        self.send_header("Content-Type", self.content_type)
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, format: str, *args: Any) -> None:
        return


@contextmanager
def _serve(
    payload: Any, *, status: int = 200, content_type: str = "application/json"
) -> Generator[str]:
    handler = type(
        "Handler",
        (_IndexHandler,),
        {
            "body": json.dumps(payload, ensure_ascii=False).encode("utf-8")
            if not isinstance(payload, bytes)
            else payload,
            "content_type": content_type,
            "status": status,
        },
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/index.json"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _site(
    external_id: str = "fzu",
    school: str = "福州大学",
    domain: str = "fzu.edu.cn",
    *,
    aliases: list[str] | None = None,
    entries: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    return {
        "external_id": external_id,
        "school": school,
        "aliases": aliases or ["福大"],
        "domain": domain,
        "entries": entries
        if entries is not None
        else [
            {
                "url": f"https://yjsy.{domain}/tzgg.htm",
                "label": "研究生院",
                "purpose": "recommendation",
            },
            {
                "url": f"https://zs.{domain}/sszs.htm",
                "label": "招生办",
                "purpose": "admission",
            },
            {"url": f"https://www.{domain}/notice.htm", "purpose": "both"},
        ],
    }


def _document(revision: int, *sites: dict[str, Any]) -> dict[str, Any]:
    return {
        "revision": revision,
        "generated_at": "2026-12-04T00:00:00Z",
        "sites": list(sites),
    }


def test_document_contract_rejects_conflicting_records() -> None:
    document = IndexDocument.model_validate(_document(1, _site()))
    assert document.revision == 1
    assert document.sites[0].entries[0].purpose == "recommendation"

    with pytest.raises(ValidationError):
        IndexDocument.model_validate(
            _document(
                1,
                _site(),
                _site(
                    external_id="xmu",
                    school="厦门大学",
                    domain="xmu.edu.cn",
                    aliases=["福大"],
                    entries=[],
                ),
            )
        )

    with pytest.raises(ValidationError):
        IndexDocument.model_validate(
            _document(
                1,
                _site(
                    entries=[{"url": "https://example.com/notice", "purpose": "both"}]
                ),
            )
        )

    with pytest.raises(ValidationError):
        IndexDocument.model_validate(
            _document(
                1,
                _site(entries=[{"url": "https://fzu.edu.cn/a", "purpose": "unknown"}]),
            )
        )

    with pytest.raises(ValidationError):
        IndexDocument.model_validate(_document(1, _site(), _site(external_id="fzu2")))

    with pytest.raises(ValidationError):
        IndexDocument.model_validate(_document(2**63, _site()))


def test_fetch_reads_json_and_reports_transport_errors() -> None:
    with _serve(_document(3, _site())) as url:
        document = fetch_document(url)
        assert document.revision == 3
        assert document.sites[0].school == "福州大学"

    with _serve(_document(3, _site()), content_type="text/html") as url:
        with pytest.raises(ApiError) as error:
            fetch_document(url)
        assert error.value.code == "official_index_invalid"

    with _serve(b"not json", content_type="application/json") as url:
        with pytest.raises(ApiError) as error:
            fetch_document(url)
        assert error.value.code == "official_index_invalid"

    with _serve(_document(3, _site()), status=500) as url:
        with pytest.raises(ApiError) as error:
            fetch_document(url)
        assert error.value.code == "official_index_unavailable"

    with pytest.raises(ApiError) as error:
        fetch_document("ftp://example.com/index.json")
    assert error.value.code == "official_index_invalid"


def test_sync_applies_records_and_ignores_older_revisions(app: FastAPI) -> None:
    session_factory = app.state.session_factory
    with _serve(_document(1, _site())) as url:
        with session_factory() as session:
            outcome = sync_official_index(session, url=url, now=NOW)
        assert outcome == {
            "status": "applied",
            "revision": 1,
            "inserted": 1,
            "updated": 0,
            "adopted": 0,
            "disabled": 0,
        }

        with session_factory() as session:
            site = session.execute(select(official_site)).mappings().one()
            entries = (
                session.execute(
                    select(official_site_entry).order_by(
                        official_site_entry.c.created_at
                    )
                )
                .mappings()
                .all()
            )
            state = session.execute(select(official_index_sync)).mappings().one()
            status = sync_status(session, url=url)
        assert site["source"] == "central"
        assert site["central_id"] == "fzu"
        assert site["aliases"] == ["福大"]
        assert site["enabled"] is True
        assert [entry["purpose"] for entry in entries] == [
            "recommendation",
            "admission",
            "both",
        ]
        assert state["revision"] == 1
        assert state["site_count"] == 1
        assert state["error"] is None
        assert status["configured"] is True
        assert status["source_url"] == url
        assert status["revision"] == 1
        assert status["site_count"] == 1

        later = NOW + timedelta(hours=1)
        with session_factory() as session:
            outcome = sync_official_index(session, url=url, now=later)
        assert outcome["status"] == "current"
        with session_factory() as session:
            state = session.execute(select(official_index_sync)).mappings().one()
        assert state["revision"] == 1
        assert iso(state["attempted_at"]) == iso(later)


def test_sync_preserves_local_overrides_and_disables_removed_sites(
    app: FastAPI,
) -> None:
    session_factory = app.state.session_factory
    second = _site(
        external_id="xmu",
        school="厦门大学",
        domain="xmu.edu.cn",
        aliases=["厦大"],
        entries=[
            {
                "url": "https://zs.xmu.edu.cn/notice.htm",
                "purpose": "admission",
            }
        ],
    )
    with _serve(_document(1, _site(), second)) as url:
        with session_factory() as session:
            sync_official_index(session, url=url, now=NOW)
        with session_factory() as session:
            fzu = (
                session.execute(
                    select(official_site).where(official_site.c.central_id == "fzu")
                )
                .mappings()
                .one()
            )
            session.execute(
                update(official_site)
                .where(official_site.c.id == fzu["id"])
                .values(notes="本地备注", enabled=False, local_enabled=False)
            )
            local_id = uuid4()
            session.execute(
                insert(official_site).values(
                    id=local_id,
                    school="本地学校",
                    domain="local.edu.cn",
                    enabled=True,
                    notes=None,
                    central_id=None,
                    aliases=[],
                    source="local",
                    local_enabled=None,
                    central_missing=False,
                    created_at=NOW,
                    updated_at=NOW,
                )
            )
            session.commit()

    changed = _site(
        entries=[{"url": "https://yjsy.fzu.edu.cn/new.htm", "purpose": "both"}]
    )
    with _serve(_document(2, changed)) as url:
        with session_factory() as session:
            outcome = sync_official_index(session, url=url, now=NOW)
        assert outcome["disabled"] == 1
        assert outcome["updated"] == 1

        with session_factory() as session:
            fzu = (
                session.execute(
                    select(official_site).where(official_site.c.central_id == "fzu")
                )
                .mappings()
                .one()
            )
            xmu = (
                session.execute(
                    select(official_site).where(official_site.c.central_id == "xmu")
                )
                .mappings()
                .one()
            )
            local = (
                session.execute(
                    select(official_site).where(official_site.c.id == local_id)
                )
                .mappings()
                .one()
            )
            entries = (
                session.execute(
                    select(official_site_entry).where(
                        official_site_entry.c.site_id == fzu["id"]
                    )
                )
                .mappings()
                .all()
            )
        assert fzu["notes"] == "本地备注"
        assert fzu["enabled"] is False
        assert fzu["local_enabled"] is False
        assert fzu["central_missing"] is False
        assert [entry["url"] for entry in entries] == [
            "https://yjsy.fzu.edu.cn/new.htm"
        ]
        assert xmu["enabled"] is False
        assert xmu["central_missing"] is True
        assert local["source"] == "local"
        assert local["enabled"] is True


def test_sync_adopts_local_site_with_same_domain(app: FastAPI) -> None:
    session_factory = app.state.session_factory
    local_id = uuid4()
    with session_factory() as session:
        session.execute(
            insert(official_site).values(
                id=local_id,
                school="福州大学",
                domain="fzu.edu.cn",
                enabled=False,
                notes="本地备注",
                central_id=None,
                aliases=[],
                source="local",
                local_enabled=None,
                central_missing=False,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        session.commit()

    with _serve(_document(1, _site())) as url:
        with session_factory() as session:
            outcome = sync_official_index(session, url=url, now=NOW)
        assert outcome["adopted"] == 1
        assert outcome["inserted"] == 0

        with session_factory() as session:
            sites = session.execute(select(official_site)).mappings().all()
            entries = session.execute(select(official_site_entry)).mappings().all()
        assert len(sites) == 1
        assert sites[0]["id"] == local_id
        assert sites[0]["source"] == "central"
        assert sites[0]["central_id"] == "fzu"
        assert sites[0]["notes"] == "本地备注"
        assert sites[0]["enabled"] is False
        assert sites[0]["local_enabled"] is False
        assert len(entries) == 3


def test_sync_reports_conflict_and_keeps_previous_revision(app: FastAPI) -> None:
    session_factory = app.state.session_factory
    local_id = uuid4()
    with session_factory() as session:
        session.execute(
            insert(official_site).values(
                id=local_id,
                school="本地学校",
                domain="local.edu.cn",
                enabled=True,
                notes=None,
                central_id=None,
                aliases=[],
                source="local",
                local_enabled=None,
                central_missing=False,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        session.commit()

    with _serve(_document(1, _site())) as url, session_factory() as session:
        sync_official_index(session, url=url, now=NOW)

    moved = _site(domain="local.edu.cn")
    with _serve(_document(2, moved)) as url:
        with session_factory() as session, pytest.raises(ApiError) as error:
            sync_official_index(session, url=url, now=NOW)
        assert error.value.code == "official_index_conflict"
        with session_factory() as session:
            state = session.execute(select(official_index_sync)).mappings().one()
            site = (
                session.execute(
                    select(official_site).where(official_site.c.central_id == "fzu")
                )
                .mappings()
                .one()
            )
        assert state["revision"] == 1
        assert state["error"]["code"] == "official_index_conflict"
        assert site["domain"] == "fzu.edu.cn"


def test_discovery_filters_sites_and_entries_by_purpose_and_alias(
    app: FastAPI,
) -> None:
    session_factory = app.state.session_factory
    fzu_id = uuid4()
    xmu_id = uuid4()
    with session_factory() as session:
        session.execute(
            insert(official_site).values(
                id=fzu_id,
                school="福州大学",
                domain="fzu.edu.cn",
                enabled=True,
                notes=None,
                central_id="fzu",
                aliases=["福大"],
                source="central",
                local_enabled=None,
                central_missing=False,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        session.execute(
            insert(official_site).values(
                id=xmu_id,
                school="厦门大学",
                domain="xmu.edu.cn",
                enabled=True,
                notes=None,
                central_id="xmu",
                aliases=["厦大"],
                source="central",
                local_enabled=None,
                central_missing=False,
                created_at=NOW,
                updated_at=NOW,
            )
        )
        for site_id, domain in ((fzu_id, "fzu.edu.cn"), (xmu_id, "xmu.edu.cn")):
            for index, purpose in enumerate(("recommendation", "admission", "both")):
                session.execute(
                    insert(official_site_entry).values(
                        id=uuid4(),
                        site_id=site_id,
                        url=f"https://yjsy.{domain}/{purpose}.htm",
                        label=None,
                        enabled=True,
                        purpose=purpose,
                        created_at=NOW + timedelta(microseconds=index),
                        updated_at=NOW,
                    )
                )
        session.commit()

    user = _current_user(app)
    service = app.state.source_discovery

    recommendation = build_context(
        type_code="pre_recommend",
        scope_year=2027,
        goal="准备本校推免",
        scope_attrs={"purpose": "recommendation", "home_school": "福大"},
    )
    sites, domains = service._load_official_sites(user, recommendation)
    assert [site.school for site in sites] == ["福州大学"]
    assert sites[0].aliases == ("福大",)
    assert sites[0].entries == (
        "https://yjsy.fzu.edu.cn/recommendation.htm",
        "https://yjsy.fzu.edu.cn/both.htm",
    )
    assert domains == {"fzu.edu.cn"}

    admission = build_context(
        type_code="pre_recommend",
        scope_year=2027,
        goal="申请外校接收",
        scope_attrs={"purpose": "admission", "target_school": "厦门大学"},
    )
    sites, domains = service._load_official_sites(user, admission)
    assert [site.school for site in sites] == ["厦门大学"]
    assert sites[0].entries == (
        "https://yjsy.xmu.edu.cn/admission.htm",
        "https://yjsy.xmu.edu.cn/both.htm",
    )
    assert domains == {"xmu.edu.cn"}


def test_school_matching_accepts_aliases() -> None:
    assert _school_matches("福大", "福州大学", ("福大",)) is True
    assert _school_matches("厦门大学", "福州大学", ("福大",)) is False


def test_purpose_selects_primary_school_and_query_templates() -> None:
    recommendation = build_context(
        type_code="pre_recommend",
        scope_year=2027,
        goal="准备推免",
        scope_attrs={
            "purpose": "recommendation",
            "home_school": "福州大学",
            "college": "数学与统计学院",
        },
    )
    assert recommendation.scope_attrs["school"] == "福州大学"
    texts = [query.text for query in build_queries(recommendation)]
    assert any("福州大学" in text and "推免" in text for text in texts)
    assert not any("接收推免生" in text for text in texts)

    admission = build_context(
        type_code="pre_recommend",
        scope_year=2027,
        goal="申请外校接收",
        scope_attrs={
            "purpose": "admission",
            "target_school": "厦门大学",
            "program": "计算机科学与技术",
        },
    )
    assert admission.scope_attrs["school"] == "厦门大学"
    texts = [query.text for query in build_queries(admission)]
    assert any("厦门大学" in text and "接收推免生" in text for text in texts)
    assert any("厦门大学" in text and "预推免" in text for text in texts)


def _current_user(app: FastAPI) -> CurrentUser:
    now = NOW
    return CurrentUser(
        user_id=UUID("00000000-0000-7000-8000-000000000001"),
        workspace_id=UUID("00000000-0000-7000-8000-000000000002"),
        email="demo@example.com",
        display_name="演示用户",
        account_type="applicant",
        status="active",
        created_at=now,
        updated_at=now,
        deleted_at=None,
        avatar_version=None,
        session_id=uuid4(),
        session_expires_at=now,
        remember=False,
    )
