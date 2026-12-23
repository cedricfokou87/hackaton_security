"""Journal de décision : chaque étape, outil, recherche, réessai et auto-correction.

Chaque événement porte un horodatage, un acteur, une étape et une durée.
Un rappel « live » permet à l'interface de diffuser le raisonnement en temps réel.
"""
import threading
from datetime import datetime, timezone


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Journal:
    def __init__(self, on_event=None):
        self.events: list[dict] = []
        self._lock = threading.Lock()
        self.on_event = on_event

    def add(self, step: str, detail: str, *, actor: str = "agent", status: str = "ok",
            resources: dict | None = None, duration_ms: int | None = None,
            kind: str = "etape", title: str | None = None) -> dict:
        from .llm import redact_obj, redact_secrets
        with self._lock:
            ev = {
                "n": len(self.events) + 1,
                "ts": now(),
                "actor": redact_secrets(actor),
                "step": step,
                "status": status,
                "detail": redact_secrets(detail),
                "resources": redact_obj(resources or {}),
                "duration_ms": duration_ms,
                "kind": kind,
                "title": redact_secrets(title or step),
            }
            self.events.append(ev)
        if self.on_event:
            try:
                self.on_event(ev)
            except Exception:
                # L'affichage ne doit jamais interrompre l'audit
                pass
        return ev

    def to_list(self) -> list[dict]:
        return list(self.events)
