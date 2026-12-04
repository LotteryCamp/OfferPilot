"""FastAPI application factory for the business API."""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from redis.exceptions import RedisError
from sqlalchemy import text
from starlette.responses import Response

from backend.agent import ModelInvocationError, StructuredModelAdapter
from backend.agent.ports import ModelAdapterPort
from backend.avatars import AvatarStore
from backend.chat.model import ChatModelPort, OpenAIChatModel
from backend.chat.service import ChatService
from backend.clock import Clock, SystemClock
from backend.config import Settings
from backend.csrf import install_csrf_protection
from backend.db import build_engine, build_lock_engine, build_session_factory
from backend.documents import FactDocumentStorage, LocalFactDocumentStorage
from backend.errors import install_exception_handlers
from backend.jobs.queue import schedule_patrol_tick
from backend.materials import (
    LocalMaterialExportStorage,
    MaterialDrafter,
    MaterialDrafterPort,
    MaterialExportStorage,
)
from backend.routers import (
    admin_settings,
    admin_source_sites,
    admin_users,
    agent_runs,
    auth,
    chat,
    fact_access,
    fact_documents,
    facts,
    materials,
    matters,
    plans,
    source_discovery,
    sources,
    tasks,
)
from backend.routers.deps import SessionDep
from backend.runtime_config import RuntimeConfig
from backend.services.agent_runs import AgentRunService
from backend.services.sources import SourceReader
from backend.sources import read_public_source
from backend.sources.discovery.service import (
    DiscoveryService,
    build_query_expander,
)

logger = logging.getLogger(__name__)


def _build_source_reader(settings: Settings) -> SourceReader:
    if settings.source_reader_url:
        from backend.sources.client import HttpSourceReader

        return HttpSourceReader(
            settings.source_reader_url, settings.source_reader_token
        )
    return read_public_source


def create_app(
    settings: Settings | None = None,
    *,
    clock: Clock | None = None,
    model_adapter: ModelAdapterPort | None = None,
    chat_model: ChatModelPort | None = None,
    agent_source_reader: SourceReader | None = None,
    material_drafter: MaterialDrafterPort | None = None,
    material_export_storage: MaterialExportStorage | None = None,
    avatar_store: AvatarStore | None = None,
    fact_document_storage: FactDocumentStorage | None = None,
) -> FastAPI:
    resolved = settings or Settings.from_env()
    runtime_config = RuntimeConfig(
        resolved,
        Path(resolved.config_file) if resolved.config_file else None,
    )
    engine = build_engine(resolved)
    lock_engine = build_lock_engine(resolved)
    session_factory = build_session_factory(engine)
    if model_adapter is None:
        try:
            model_adapter = StructuredModelAdapter.from_backend_adapter(
                lambda: runtime_config.current()
            )
        except ModelInvocationError:
            model_adapter = None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        try:
            app.state.agent_runs.mark_interrupted_runs()
        except Exception:
            logger.warning("无法标记重启前的 Agent 运行", exc_info=True)
        try:
            app.state.source_discovery.mark_interrupted_runs()
        except Exception:
            logger.warning("无法标记重启前的来源发现运行", exc_info=True)
        try:
            app.state.chat.mark_interrupted_turns()
        except Exception:
            logger.warning("无法标记重启前的助手回合", exc_info=True)
        try:
            schedule_patrol_tick(
                redis_url=runtime_config.current().redis_url,
                tick_seconds=(
                    runtime_config.current().source_discovery.patrol_tick_seconds
                ),
            )
        except RedisError:
            logger.warning("无法安排来源巡检任务", exc_info=True)
        yield
        engine.dispose()
        lock_engine.dispose()

    app = FastAPI(
        title="OfferPilot API",
        version="0.1.0",
        description="Multi-user business API for the core flow.",
        lifespan=lifespan,
    )
    app.state.runtime_config = runtime_config
    app.state.engine = engine
    app.state.lock_engine = lock_engine
    app.state.session_factory = session_factory
    app.state.clock = clock or SystemClock()
    source_reader = agent_source_reader or _build_source_reader(resolved)
    app.state.source_reader = source_reader
    app.state.source_discovery = DiscoveryService(
        runtime_config,
        session_factory,
        app.state.clock,
        call_model=build_query_expander(runtime_config),
    )
    app.state.agent_runs = AgentRunService(
        runtime_config,
        session_factory,
        lock_engine,
        app.state.clock,
        model_adapter,
        source_reader=source_reader,
        source_discovery=app.state.source_discovery,
    )
    app.state.material_drafter = material_drafter or MaterialDrafter(
        lambda: runtime_config.current()
    )
    app.state.material_export_storage = (
        material_export_storage
        or LocalMaterialExportStorage(Path(resolved.material_export_dir))
    )
    app.state.avatar_store = avatar_store or AvatarStore(Path(resolved.avatar_dir))
    app.state.fact_document_storage = fact_document_storage or LocalFactDocumentStorage(
        Path(resolved.fact_document_dir)
    )
    app.state.chat = ChatService(
        runtime_config,
        session_factory,
        lock_engine,
        app.state.clock,
        chat_model or OpenAIChatModel(lambda: runtime_config.current()),
        agent_runs=app.state.agent_runs,
        material_drafter=app.state.material_drafter,
        material_export_storage=app.state.material_export_storage,
        source_reader=source_reader,
        discovery=app.state.source_discovery,
    )
    install_exception_handlers(app)
    install_csrf_protection(app, resolved.allowed_origins)

    @app.middleware("http")
    async def refresh_runtime_config(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        runtime_config.refresh_if_changed()
        return await call_next(request)

    @app.get("/healthz", tags=["health"])
    def healthz(session: SessionDep) -> dict[str, str]:
        with session.begin():
            session.execute(text("SELECT 1"))
        return {"status": "ok"}

    app.include_router(auth.router, prefix=resolved.api_prefix)
    app.include_router(admin_settings.router, prefix=resolved.api_prefix)
    app.include_router(admin_source_sites.router, prefix=resolved.api_prefix)
    app.include_router(admin_users.router, prefix=resolved.api_prefix)
    app.include_router(matters.router, prefix=resolved.api_prefix)
    app.include_router(facts.router, prefix=resolved.api_prefix)
    app.include_router(fact_documents.router, prefix=resolved.api_prefix)
    app.include_router(fact_access.router, prefix=resolved.api_prefix)
    app.include_router(fact_access.grants_router, prefix=resolved.api_prefix)
    app.include_router(sources.router, prefix=resolved.api_prefix)
    app.include_router(source_discovery.router, prefix=resolved.api_prefix)
    app.include_router(plans.router, prefix=resolved.api_prefix)
    app.include_router(tasks.router, prefix=resolved.api_prefix)
    app.include_router(agent_runs.router, prefix=resolved.api_prefix)
    app.include_router(materials.router, prefix=resolved.api_prefix)
    app.include_router(chat.router, prefix=resolved.api_prefix)
    return app


def run() -> None:
    uvicorn.run(
        create_app(),
        host=os.environ.get("OFFERPILOT_HOST", "127.0.0.1"),
        port=int(os.environ.get("OFFERPILOT_PORT", "8000")),
    )
