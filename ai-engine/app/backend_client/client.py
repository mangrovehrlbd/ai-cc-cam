"""HTTP client for the backend's internal API (authenticated with X-API-Key).

The engine never accesses PostgreSQL directly; this client is its only path to the backend.
"""

import logging
import uuid
from typing import Any

import httpx

from app.schemas.models import CameraConfig

logger = logging.getLogger(__name__)

API = "/api/v1/internal"


class BackendError(Exception):
    def __init__(self, message: str, status: int | None = None, body: Any = None):
        super().__init__(message)
        self.status = status
        self.body = body


class TransientError(BackendError):
    """Network failure, timeout, 5xx or 429 — retry later."""


class AuthError(BackendError):
    """401/403 — the API key is wrong or deactivated."""


class RequestRejected(BackendError):
    """422 or another permanent 4xx — do not retry the same payload."""


class BackendClient:
    def __init__(self, base_url: str, api_key: str, *, timeout: float = 10.0, verify: bool = True,
                 transport: httpx.BaseTransport | None = None):
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"), timeout=timeout, verify=verify, transport=transport,
            headers={"X-API-Key": api_key, "User-Agent": "cctv-ai-engine"},
        )

    def close(self) -> None:
        self._client.close()

    def _request(self, method: str, path: str, **kwargs) -> Any:
        try:
            resp = self._client.request(method, API + path, **kwargs)
        except httpx.HTTPError as exc:
            raise TransientError(f"network error: {exc.__class__.__name__}") from exc
        if resp.status_code >= 500 or resp.status_code == 429:
            raise TransientError(f"backend returned {resp.status_code}", resp.status_code)
        if resp.status_code in (401, 403):
            raise AuthError(f"backend rejected credentials ({resp.status_code})", resp.status_code)
        if resp.status_code >= 400:
            try:
                body = resp.json()
            except ValueError:
                body = resp.text[:500]
            raise RequestRejected(f"backend rejected request ({resp.status_code})", resp.status_code, body)
        return resp.json() if resp.content else None

    # ------------------------------------------------------------------ events
    def send_events(self, payloads: list[dict]) -> dict:
        return self._request("POST", "/events/batch", json={"events": payloads})

    def send_event(self, payload: dict) -> dict:
        return self._request("POST", "/events", json=payload)

    def upload_evidence(self, camera_id: str, jpeg: bytes) -> str:
        body = self._request("POST", "/evidence", data={"camera_id": camera_id},
                             files={"file": ("evidence.jpg", jpeg, "image/jpeg")})
        return body["evidence_ref"]

    # ------------------------------------------------------------------ configuration
    def camera_configs(self) -> list[CameraConfig]:
        return [CameraConfig.model_validate(c) for c in self._request("GET", "/cameras/config")]

    def zones(self) -> list[dict]:
        return self._request("GET", "/zones")

    def enrollments(self) -> list[dict]:
        return self._request("GET", "/enrollments")

    def enrollment_result(self, profile_id: uuid.UUID, payload: dict) -> None:
        self._request("POST", f"/enrollments/{profile_id}/result", json=payload)

    # ------------------------------------------------------------------ health
    def camera_health(self, camera_id: uuid.UUID, payload: dict) -> None:
        self._request("POST", f"/cameras/{camera_id}/health", json=payload)

    def report_status(self, payload: dict) -> None:
        self._request("POST", "/status", json=payload)
