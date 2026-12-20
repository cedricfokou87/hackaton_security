"""Journal de décision : chaque étape, les ressources utilisées, l'acteur, l'horodatage. Affiché dans l'interface."""
import threading
from datetime import datetime, timezone


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Journal:
    def __init__(self):
        self.events: list[dict] = []
        self._lock = threading.Lock()

    def add(self, step: str, detail: str, *, actor: str = "agent", status: str = "ok",
            resources: dict | None = None, duration_ms: int | None = None) -> dict:
        with self._lock:
            ev = {"n": len(self.events) + 1, "ts": now(), "actor": actor, "step": step, "status": status,
                  "detail": detail, "resources": resources or {}, "duration_ms": duration_ms}
            self.events.append(ev)
            return ev

    def to_list(self) -> list[dict]:
        return list(self.events)
