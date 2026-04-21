"""Tiny JSON-on-disk cache with per-entry TTL.

Used for price and float lookups so we can re-run the analyzer without
re-hitting rate-limited APIs.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from threading import Lock
from typing import Any


class JSONFileCache:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            try:
                with open(self.path, encoding="utf-8") as f:
                    self._data = json.load(f)
            except (OSError, json.JSONDecodeError):
                self._data = {}

    def _persist(self) -> None:
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._data, f)
        tmp.replace(self.path)

    def get(self, key: str, ttl_seconds: int) -> Any | None:
        with self._lock:
            entry = self._data.get(key)
            if not entry:
                return None
            if time.time() - entry.get("t", 0) > ttl_seconds:
                return None
            return entry.get("v")

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = {"t": time.time(), "v": value}
            self._persist()

    def keys(self) -> list[str]:
        with self._lock:
            return list(self._data.keys())
