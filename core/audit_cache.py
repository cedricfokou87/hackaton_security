"""Cache déterministe des audits, indexé par empreinte du document et versions."""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path

from . import config

_LOCK = threading.Lock()
_MEMORY: dict[str, dict] = {}
_CACHE_DIR = config.ROOT / ".cache" / "audits"


def document_sha256(data: bytes) -> str:
    return hashlib.sha256(data or b"").hexdigest()


def cache_key(doc_sha256: str, model_name: str, language: str, extra: str = "") -> str:
    raw = "|".join([
        doc_sha256 or "",
        model_name or "",
        language or "fr",
        config.PROMPT_VERSION,
        config.SCORING_VERSION,
        extra or "",
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _path(key: str) -> Path:
    return _CACHE_DIR / f"{key}.json"


def get(key: str) -> dict | None:
    with _LOCK:
        hit = _MEMORY.get(key)
        if hit is not None:
            return json.loads(json.dumps(hit))
    path = _path(key)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    with _LOCK:
        _MEMORY[key] = payload
    return json.loads(json.dumps(payload))


def put(key: str, payload: dict) -> None:
    clean = json.loads(json.dumps(payload, ensure_ascii=False, default=str))
    with _LOCK:
        _MEMORY[key] = clean
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _path(key).write_text(json.dumps(clean, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def clear() -> None:
    with _LOCK:
        _MEMORY.clear()
    if _CACHE_DIR.exists():
        for path in _CACHE_DIR.glob("*.json"):
            try:
                path.unlink()
            except OSError:
                pass
