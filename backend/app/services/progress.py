"""Investigation progress tracking.

Each step update is:
1. stored in memory (so the frontend can poll GET /investigations/{id}/progress), and
2. published to InsForge realtime (when InsForge is configured).
"""

import threading
import time
from datetime import datetime, timezone

from app.services.insforge import AuthUser, insforge_service

STEPS: list[tuple[str, str]] = [
    ("pods", "Checking Pods"),
    ("logs", "Reading Logs"),
    ("events", "Analyzing Events"),
    ("deployments", "Inspecting Deployments"),
    ("network", "Checking Networking"),
    ("ai", "AI Reasoning"),
    ("root_cause", "Root Cause Found"),
]
STEP_LABELS = dict(STEPS)

_STORE_TTL_SECONDS = 15 * 60
_store: dict[str, dict] = {}
_store_lock = threading.Lock()


def _cleanup() -> None:
    cutoff = time.monotonic() - _STORE_TTL_SECONDS
    for key in [k for k, v in _store.items() if v["touched"] < cutoff]:
        _store.pop(key, None)


class ProgressReporter:
    def __init__(self, investigation_id: str, user: AuthUser):
        self.investigation_id = investigation_id
        self.user = user
        self.steps = [
            {"step": key, "label": label, "status": "pending", "message": ""} for key, label in STEPS
        ]
        with _store_lock:
            _cleanup()
            _store[investigation_id] = {"user_id": user.id, "steps": self.steps, "done": False,
                                        "touched": time.monotonic()}

    def update(self, step: str, status: str, message: str = "") -> None:
        """status: pending | running | done | failed | skipped"""
        for s in self.steps:
            if s["step"] == step:
                s["status"] = status
                s["message"] = message
        with _store_lock:
            if self.investigation_id in _store:
                _store[self.investigation_id]["touched"] = time.monotonic()

        insforge_service.publish_progress(self.user, {
            "investigation_id": self.investigation_id,
            "step": step,
            "label": STEP_LABELS.get(step, step),
            "status": status,
            "message": message[:300],
        })

    def finish(self, status: str = "done") -> None:
        with _store_lock:
            if self.investigation_id in _store:
                _store[self.investigation_id]["done"] = True
        insforge_service.publish_progress(self.user, {
            "investigation_id": self.investigation_id,
            "step": "complete",
            "label": "Investigation complete",
            "status": status,
            "message": datetime.now(timezone.utc).isoformat(),
        })


def get_progress(investigation_id: str, user_id: str) -> dict | None:
    with _store_lock:
        entry = _store.get(investigation_id)
        if not entry or entry["user_id"] != user_id:
            return None
        return {"investigation_id": investigation_id, "steps": entry["steps"], "done": entry["done"]}
