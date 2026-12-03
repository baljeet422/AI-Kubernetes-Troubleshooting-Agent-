"""InsForge integration: authentication, investigation history and realtime progress.

FastAPI stays the orchestrator. It talks to InsForge over its REST API using
the *signed-in user's* access token, so InsForge row-level security decides
what each user can read and write.

- Auth:     GET  {INSFORGE_URL}/api/auth/sessions/current
- History:  POST/GET {INSFORGE_URL}/api/database/records/investigations
- Progress: POST {INSFORGE_URL}/api/database/records/investigation_progress
            A database trigger publishes every inserted row to the realtime
            channel `investigation:<id>` (see migrations/).

When INSFORGE_URL is empty the service runs in "local mode": no login, and
history is kept in memory so the app still works on a laptop.
"""

import hashlib
import threading
import time
from collections import deque
from dataclasses import dataclass

import httpx
from loguru import logger

from app.core import errors
from app.core.config import settings

TOKEN_CACHE_SECONDS = 60
HISTORY_COLUMNS = "id,created_at,cluster_context,namespace,status,root_cause,category,confidence,duration_ms"


@dataclass
class AuthUser:
    id: str
    email: str
    token: str | None = None


LOCAL_USER = AuthUser(id="local-user", email="local@localhost", token=None)


class InsForgeService:
    def __init__(self):
        self.enabled = settings.insforge_enabled
        self.base_url = settings.insforge_url.rstrip("/")
        self._token_cache: dict[str, tuple[float, AuthUser]] = {}
        self._local_history: deque[dict] = deque(maxlen=100)
        self._lock = threading.Lock()
        self._http = httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0)) if self.enabled else None

    def _headers(self, token: str) -> dict:
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        return headers

    # ---- Authentication ----------------------------------------------------

    def verify_token(self, token: str | None) -> AuthUser:
        if not self.enabled:
            return LOCAL_USER
        if not token:
            raise errors.not_authenticated()

        key = hashlib.sha256(token.encode()).hexdigest()
        cached = self._token_cache.get(key)
        if cached and cached[0] > time.monotonic():
            return cached[1]

        try:
            resp = self._http.get(f"{self.base_url}/api/auth/sessions/current", headers=self._headers(token))
        except httpx.HTTPError as exc:
            logger.error("InsForge auth check failed: {}", exc)
            raise errors.AppError(
                code="auth_service_unavailable",
                title="Authentication service unavailable",
                message="Could not reach InsForge to verify your session.",
                hints=["Check INSFORGE_URL in backend/.env", "Check your internet connection"],
                http_status=503,
            ) from exc

        if resp.status_code != 200:
            raise errors.not_authenticated()
        user = (resp.json() or {}).get("user") or {}
        if not user.get("id"):
            raise errors.not_authenticated()

        auth_user = AuthUser(id=user["id"], email=user.get("email", ""), token=token)
        self._token_cache[key] = (time.monotonic() + TOKEN_CACHE_SECONDS, auth_user)
        return auth_user

    # ---- Investigation history ----------------------------------------------

    def save_investigation(self, user: AuthUser, record: dict) -> None:
        record = {**record, "user_id": user.id}
        if not self.enabled:
            with self._lock:
                self._local_history.appendleft(record)
            return
        try:
            resp = self._http.post(
                f"{self.base_url}/api/database/records/investigations",
                headers={**self._headers(user.token), "Prefer": "return=minimal"},
                json=[record],
            )
            if resp.status_code >= 300:
                logger.warning("Saving investigation failed ({}): {}", resp.status_code, resp.text[:300])
            else:
                logger.info("Investigation {} saved to InsForge", record.get("id"))
        except httpx.HTTPError as exc:
            logger.warning("Saving investigation failed: {}", exc)

    def list_investigations(self, user: AuthUser, limit: int = 20) -> list[dict]:
        if not self.enabled:
            with self._lock:
                items = list(self._local_history)[:limit]
            return [{k: v for k, v in i.items() if k in HISTORY_COLUMNS.split(",")} for i in items]
        try:
            resp = self._http.get(
                f"{self.base_url}/api/database/records/investigations",
                headers=self._headers(user.token),
                params={"select": HISTORY_COLUMNS, "order": "created_at.desc", "limit": str(limit)},
            )
        except httpx.HTTPError as exc:
            logger.warning("Loading history failed: {}", exc)
            raise _history_unavailable() from exc
        if resp.status_code == 401:
            raise errors.not_authenticated()
        if resp.status_code >= 300:
            logger.warning("Loading history failed ({}): {}", resp.status_code, resp.text[:300])
            raise _history_unavailable()
        return resp.json() or []

    def get_investigation(self, user: AuthUser, investigation_id: str) -> dict | None:
        if not self.enabled:
            with self._lock:
                return next((i for i in self._local_history if i.get("id") == investigation_id), None)
        resp = self._http.get(
            f"{self.base_url}/api/database/records/investigations",
            headers=self._headers(user.token),
            params={"select": "*", "id": f"eq.{investigation_id}", "limit": "1"},
        )
        if resp.status_code >= 300:
            return None
        rows = resp.json() or []
        return rows[0] if rows else None

    # ---- Realtime progress --------------------------------------------------

    def publish_progress(self, user: AuthUser, event: dict) -> None:
        """Insert a progress row; the InsForge trigger broadcasts it over realtime."""
        if not self.enabled or not user.token:
            return
        try:
            resp = self._http.post(
                f"{self.base_url}/api/database/records/investigation_progress",
                headers={**self._headers(user.token), "Prefer": "return=minimal"},
                json=[{**event, "user_id": user.id}],
            )
            if resp.status_code >= 300:
                logger.warning("Publishing progress failed ({}): {}", resp.status_code, resp.text[:200])
        except httpx.HTTPError as exc:
            logger.warning("Publishing progress failed: {}", exc)


def _history_unavailable() -> errors.AppError:
    return errors.AppError(
        code="history_unavailable",
        title="Could not load investigation history",
        message="InsForge did not return the investigation history.",
        hints=["Apply the database migration: npx -y @insforge/cli db migrations up --all"],
        http_status=502,
    )


insforge_service = InsForgeService()
