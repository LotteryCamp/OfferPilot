"""Application configuration for the OfferPilot business API."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

MAX_DURATION_SECONDS = 3_153_600_000

_DEFAULT_PORTS = {"http": 80, "https": 443}


@dataclass(frozen=True, slots=True)
class SourceDiscoverySettings:
    """Search, crawler, and patrol settings for public source discovery."""

    search_provider: str = "bocha"
    bocha_api_key: str = ""
    serper_api_key: str = ""
    search_api_url: str = ""
    search_timeout_seconds: float = 15.0
    search_max_results: int = 10
    crawler_enabled: bool = True
    crawler_max_pages: int = 3
    crawler_per_host_delay_seconds: float = 1.0
    crawler_max_candidates_per_site: int = 20
    patrol_tick_seconds: int = 300
    patrol_refresh_interval_seconds: int = 86_400
    patrol_discovery_interval_seconds: int = 86_400
    patrol_batch_size: int = 20


def normalize_origin(value: str) -> str | None:
    """Return ``scheme://host[:port]`` in canonical form, or ``None`` if invalid."""
    try:
        parts = urlsplit(value.strip())
        scheme = parts.scheme.lower()
        if scheme not in _DEFAULT_PORTS or parts.hostname is None:
            return None
        if parts.username is not None or parts.password is not None:
            return None
        if parts.path not in ("", "/") or parts.query or parts.fragment:
            return None
        port = parts.port
    except ValueError:
        return None
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    if port is None or port == _DEFAULT_PORTS[scheme]:
        return f"{scheme}://{host}"
    return f"{scheme}://{host}:{port}"


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings for the business API."""

    database_url: str
    api_prefix: str = "/api/v1"
    timezone: str = "Asia/Shanghai"
    model_provider: str = "OpenAI 兼容模型服务"
    model_name: str = ""
    model_api_url: str = ""
    model_api_key: str = ""
    model_timeout_seconds: float = 180.0
    session_ttl_seconds: int = 43_200
    remember_session_ttl_seconds: int = 2_592_000
    cookie_secure: bool = False
    allowed_origins: tuple[str, ...] = ()
    login_ip_window_seconds: int = 300
    login_ip_limit: int = 60
    login_email_window_seconds: int = 900
    login_email_limit: int = 5
    login_lock_seconds: int = 900
    material_export_dir: str = "var/material_exports"
    avatar_dir: str = "var/avatars"
    fact_document_dir: str = "var/fact_documents"
    source_reader_url: str = ""
    source_reader_token: str = ""
    config_file: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    official_index_url: str = ""
    source_discovery: SourceDiscoverySettings = field(
        default_factory=SourceDiscoverySettings
    )

    @classmethod
    def from_env(cls) -> Settings:
        database_url = os.environ.get("OFFERPILOT_DATABASE_URL") or os.environ.get(
            "DATABASE_URL"
        )
        if not database_url:
            raise RuntimeError("OFFERPILOT_DATABASE_URL or DATABASE_URL must be set")
        return cls(
            database_url=database_url,
            timezone=os.environ.get("OFFERPILOT_TIMEZONE", "Asia/Shanghai"),
            model_provider=os.environ.get(
                "OFFERPILOT_MODEL_PROVIDER", "OpenAI 兼容模型服务"
            ),
            model_name=os.environ.get("OFFERPILOT_MODEL_NAME", ""),
            model_api_url=os.environ.get("OFFERPILOT_MODEL_API_URL", ""),
            model_api_key=os.environ.get("OFFERPILOT_MODEL_API_KEY", ""),
            model_timeout_seconds=_positive_float_env(
                "OFFERPILOT_MODEL_TIMEOUT_SECONDS", 180.0
            ),
            session_ttl_seconds=_int_env("OFFERPILOT_SESSION_TTL_SECONDS", 43_200),
            remember_session_ttl_seconds=_int_env(
                "OFFERPILOT_REMEMBER_SESSION_TTL_SECONDS", 2_592_000
            ),
            cookie_secure=_bool_env("OFFERPILOT_COOKIE_SECURE", False),
            allowed_origins=_origins_env("OFFERPILOT_ALLOWED_ORIGINS"),
            login_ip_window_seconds=_int_env("OFFERPILOT_LOGIN_IP_WINDOW_SECONDS", 300),
            login_ip_limit=_non_negative_int_env("OFFERPILOT_LOGIN_IP_LIMIT", 60),
            login_email_window_seconds=_int_env(
                "OFFERPILOT_LOGIN_EMAIL_WINDOW_SECONDS", 900
            ),
            login_email_limit=_non_negative_int_env("OFFERPILOT_LOGIN_EMAIL_LIMIT", 5),
            login_lock_seconds=_int_env("OFFERPILOT_LOGIN_LOCK_SECONDS", 900),
            material_export_dir=(
                os.environ.get("OFFERPILOT_MATERIAL_EXPORT_DIR", "").strip()
                or "var/material_exports"
            ),
            avatar_dir=(
                os.environ.get("OFFERPILOT_AVATAR_DIR", "").strip() or "var/avatars"
            ),
            fact_document_dir=(
                os.environ.get("OFFERPILOT_FACT_DOCUMENT_DIR", "").strip()
                or "var/fact_documents"
            ),
            source_reader_url=_optional_str_env("OFFERPILOT_SOURCE_READER_URL") or "",
            source_reader_token=_optional_str_env("OFFERPILOT_SOURCE_READER_TOKEN")
            or "",
            config_file=_optional_str_env("OFFERPILOT_CONFIG_FILE"),
            redis_url=os.environ.get(
                "OFFERPILOT_REDIS_URL", "redis://localhost:6379/0"
            ).strip()
            or "redis://localhost:6379/0",
            official_index_url=os.environ.get(
                "OFFERPILOT_OFFICIAL_INDEX_URL", ""
            ).strip(),
            source_discovery=_source_discovery_env(),
        )


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    value = int(raw.strip())
    if value <= 0:
        raise RuntimeError(f"{name} must be a positive integer")
    if value > MAX_DURATION_SECONDS:
        raise RuntimeError(f"{name} must not exceed {MAX_DURATION_SECONDS}")
    return value


def _non_negative_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    value = int(raw.strip())
    if value < 0:
        raise RuntimeError(f"{name} must be a non-negative integer")
    return value


def _positive_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw.strip())
    except ValueError:
        raise RuntimeError(f"{name} must be a number") from None
    if value <= 0:
        raise RuntimeError(f"{name} must be a positive number")
    if not math.isfinite(value):
        raise RuntimeError(f"{name} must be finite")
    return value


def _optional_str_env(name: str) -> str | None:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return None
    return raw.strip()


def _origins_env(name: str) -> tuple[str, ...]:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return ()
    origins: list[str] = []
    for item in raw.split(","):
        candidate = item.strip()
        if not candidate:
            continue
        normalized = normalize_origin(candidate)
        if normalized is None:
            raise RuntimeError(f"{name} contains an invalid origin: {candidate}")
        if normalized not in origins:
            origins.append(normalized)
    return tuple(origins)


def _source_discovery_env() -> SourceDiscoverySettings:
    provider = (
        os.environ.get("OFFERPILOT_SOURCE_SEARCH_PROVIDER", "bocha").strip().lower()
    )
    if provider not in {"bocha", "serper"}:
        raise RuntimeError(
            "OFFERPILOT_SOURCE_SEARCH_PROVIDER must be 'bocha' or 'serper'"
        )
    return SourceDiscoverySettings(
        search_provider=provider,
        bocha_api_key=os.environ.get("OFFERPILOT_BOCHA_API_KEY", "").strip(),
        serper_api_key=os.environ.get("OFFERPILOT_SERPER_API_KEY", "").strip(),
        search_api_url=os.environ.get("OFFERPILOT_SOURCE_SEARCH_API_URL", "").strip(),
        search_timeout_seconds=_positive_float_env(
            "OFFERPILOT_SOURCE_SEARCH_TIMEOUT_SECONDS", 15.0
        ),
        search_max_results=_int_env("OFFERPILOT_SOURCE_SEARCH_MAX_RESULTS", 10),
        crawler_enabled=_bool_env("OFFERPILOT_SOURCE_CRAWLER_ENABLED", True),
        crawler_max_pages=_int_env("OFFERPILOT_SOURCE_CRAWLER_MAX_PAGES", 3),
        crawler_per_host_delay_seconds=_positive_float_env(
            "OFFERPILOT_SOURCE_CRAWLER_DELAY_SECONDS", 1.0
        ),
        crawler_max_candidates_per_site=_int_env(
            "OFFERPILOT_SOURCE_CRAWLER_MAX_CANDIDATES", 20
        ),
        patrol_tick_seconds=_int_env("OFFERPILOT_PATROL_TICK_SECONDS", 300),
        patrol_refresh_interval_seconds=_int_env(
            "OFFERPILOT_PATROL_REFRESH_SECONDS", 86_400
        ),
        patrol_discovery_interval_seconds=_int_env(
            "OFFERPILOT_PATROL_DISCOVERY_SECONDS", 86_400
        ),
        patrol_batch_size=_int_env("OFFERPILOT_PATROL_BATCH_SIZE", 20),
    )


def _bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise RuntimeError(f"{name} must be a boolean")
