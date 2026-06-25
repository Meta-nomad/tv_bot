import json
import time
from pathlib import Path
from typing import Any

from config.settings import get_settings


class CacheService:
    def __init__(self, cache_dir: Path | None = None, ttl_seconds: int | None = None) -> None:
        cfg = get_settings()
        self._dir = cache_dir or cfg.cache_dir
        self._ttl = ttl_seconds if ttl_seconds is not None else cfg.cache_ttl_hours * 3600
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in key.lower())
        return self._dir / f"{safe}.json"

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        if time.time() - payload.get("ts", 0) > self._ttl:
            return None
        return payload.get("data")

    def set(self, key: str, data: Any) -> None:
        path = self._path(key)
        payload = {"ts": time.time(), "data": data}
        path.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")

    def clear_all(self) -> None:
        if not self._dir.exists():
            return
        for path in self._dir.glob("*.json"):
            try:
                path.unlink()
            except OSError:
                pass
