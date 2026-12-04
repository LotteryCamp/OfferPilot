"""Background worker construction for discovery, refresh, and patrol jobs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.clock import Clock, SystemClock
from backend.config import Settings
from backend.db import build_engine, build_session_factory
from backend.runtime_config import RuntimeConfig
from backend.services.source_refresh import SourceRefreshService
from backend.sources.discovery.service import DiscoveryService, build_query_expander


@dataclass(frozen=True, slots=True)
class WorkerContext:
    config: RuntimeConfig
    engine: Engine
    session_factory: sessionmaker[Session]
    clock: Clock
    discovery: DiscoveryService
    refresh: SourceRefreshService


_context: WorkerContext | None = None


def build_worker_context() -> WorkerContext:
    global _context
    if _context is None:
        settings = Settings.from_env()
        config = RuntimeConfig(
            settings,
            Path(settings.config_file) if settings.config_file else None,
        )
        engine = build_engine(settings)
        session_factory = build_session_factory(engine)
        clock: Clock = SystemClock()
        discovery = DiscoveryService(
            config,
            session_factory,
            clock,
            call_model=build_query_expander(config),
        )
        refresh = SourceRefreshService(session_factory, clock)
        discovery.mark_interrupted_runs()
        _context = WorkerContext(
            config=config,
            engine=engine,
            session_factory=session_factory,
            clock=clock,
            discovery=discovery,
            refresh=refresh,
        )
    _context.config.refresh_if_changed(force=True)
    return _context
