"""Private storage for material export files."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Protocol


class MaterialExportStorage(Protocol):
    def write(self, object_key: str, data: bytes) -> None: ...

    def read(self, object_key: str) -> bytes: ...

    def delete(self, object_key: str) -> None: ...


class LocalMaterialExportStorage:
    """Store export files under a private directory on the application host."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def write(self, object_key: str, data: bytes) -> None:
        path = self._path(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=path.parent,
            prefix=".export-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(temporary, path)
        finally:
            if temporary.exists():
                temporary.unlink()

    def read(self, object_key: str) -> bytes:
        return self._path(object_key).read_bytes()

    def delete(self, object_key: str) -> None:
        path = self._path(object_key)
        try:
            path.unlink()
        except FileNotFoundError:
            return

    def _path(self, object_key: str) -> Path:
        if not object_key or object_key.startswith("/") or "\\" in object_key:
            raise ValueError("invalid object key")
        parts = object_key.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise ValueError("invalid object key")
        candidate = self._root.joinpath(*parts).resolve()
        root = self._root.resolve()
        if root not in candidate.parents:
            raise ValueError("object key escapes storage root")
        return candidate
