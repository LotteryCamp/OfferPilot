"""Create the runtime configuration file with defaults on first start."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import yaml

from backend.config import Settings


def main() -> None:
    path = Path(os.environ["OFFERPILOT_CONFIG_FILE"])
    if path.exists():
        return

    database_url = os.environ.get("OFFERPILOT_DATABASE_URL") or os.environ.get(
        "DATABASE_URL"
    )
    if not database_url:
        raise RuntimeError("OFFERPILOT_DATABASE_URL or DATABASE_URL must be set")
    settings = Settings(database_url=database_url)
    document = {
        "model": {
            "provider": settings.model_provider,
            "name": settings.model_name,
            "api_url": settings.model_api_url,
            "api_key": settings.model_api_key,
            "timeout_seconds": settings.model_timeout_seconds,
        },
        "auth": {
            "session_ttl_seconds": settings.session_ttl_seconds,
            "remember_session_ttl_seconds": settings.remember_session_ttl_seconds,
            "login_ip_window_seconds": settings.login_ip_window_seconds,
            "login_ip_limit": settings.login_ip_limit,
            "login_email_window_seconds": settings.login_email_window_seconds,
            "login_email_limit": settings.login_email_limit,
            "login_lock_seconds": settings.login_lock_seconds,
        },
        "timezone": settings.timezone,
    }

    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            yaml.safe_dump(document, handle, allow_unicode=True, sort_keys=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    main()