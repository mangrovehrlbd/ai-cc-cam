"""Configuration and enrolment synchronisation.

* Camera/zone/line configuration comes from the backend (or, for offline development, a local
  YAML file). The last good backend config is cached *encrypted* (it contains stream credentials)
  so the engine can start while the backend is briefly unavailable.
* Enrolment sync loads templates for ENROLLED profiles into the gallery and deletes local
  templates whose profiles were revoked (only after a successful fetch).
"""

import json
import logging
import uuid
from pathlib import Path

import numpy as np
import yaml
from cryptography.fernet import Fernet, InvalidToken

from app.backend_client.client import BackendClient, BackendError
from app.recognition.identity import Gallery
from app.recognition.store import BiometricStore, BiometricStoreError
from app.schemas.models import CameraConfig

logger = logging.getLogger(__name__)


class ConfigProvider:
    def fetch(self) -> list[CameraConfig]:
        raise NotImplementedError


class FileConfigProvider(ConfigProvider):
    """Offline development: cameras.local.yaml with the same shape as the backend config."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def fetch(self) -> list[CameraConfig]:
        data = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        return [CameraConfig.model_validate(c) for c in data.get("cameras", [])]


class BackendConfigProvider(ConfigProvider):
    def __init__(self, client: BackendClient, cache_path: Path, encryption_key: str = ""):
        self.client = client
        self.cache_path = Path(cache_path)
        self._fernet = Fernet(encryption_key.encode()) if encryption_key else None

    def fetch(self) -> list[CameraConfig]:
        try:
            configs = self.client.camera_configs()
        except BackendError as exc:
            cached = self._load_cache()
            if cached is None:
                raise
            logger.warning("Backend config unavailable (%s); using cached configuration", exc)
            return cached
        self._save_cache(configs)
        return configs

    def _save_cache(self, configs: list[CameraConfig]) -> None:
        data = [c.model_dump(mode="json") for c in configs]
        if self._fernet is None:  # never write credentials in plain text
            for c in data:
                c["stream_url"] = None
            raw = json.dumps({"encrypted": False, "cameras": data}).encode()
        else:
            raw = self._fernet.encrypt(json.dumps({"cameras": data}).encode())
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_bytes(raw)

    def _load_cache(self) -> list[CameraConfig] | None:
        if not self.cache_path.exists():
            return None
        raw = self.cache_path.read_bytes()
        try:
            if self._fernet is not None and not raw.startswith(b"{"):
                raw = self._fernet.decrypt(raw)
            data = json.loads(raw)
        except (InvalidToken, ValueError):
            logger.warning("Config cache unreadable; ignoring")
            return None
        return [CameraConfig.model_validate(c) for c in data.get("cameras", [])]


class EnrollmentSync:
    def __init__(self, client: BackendClient | None, store: BiometricStore | None, gallery: Gallery):
        self.client = client
        self.store = store
        self.gallery = gallery
        self.pending: list[dict] = []
        self.labels: dict[uuid.UUID, str] = {}  # employee_id -> employee_code (display only)
        self.missing_templates: list[str] = []
        self.last_error: str | None = None

    def sync(self) -> dict:
        if self.store is None:
            return {"enrolled": 0, "pending": 0, "removed": 0}
        if self.client is None:  # offline: use whatever is stored locally
            self._load(self.store.profile_ids())
            return {"enrolled": len(self.gallery), "pending": 0, "removed": 0}
        try:
            items = self.client.enrollments()
        except BackendError as exc:
            self.last_error = str(exc)
            logger.warning("Enrolment sync failed: %s", exc)
            return {"error": str(exc)}
        self.last_error = None
        authorised = {uuid.UUID(i["profile_id"]) for i in items}
        self.labels = {uuid.UUID(i["employee_id"]): i.get("employee_code") or i["employee_id"][:8] for i in items}
        enrolled = [uuid.UUID(i["profile_id"]) for i in items if i["status"] == "ENROLLED"]
        self.pending = [i for i in items if i["status"] == "PENDING"]
        removed = 0
        for pid in self.store.profile_ids():
            if pid not in authorised:  # revoked, employee deactivated or deleted
                self.store.delete(pid)
                removed += 1
        self._load(enrolled)
        if removed:
            logger.info("Removed %d revoked face template(s)", removed)
        return {"enrolled": len(self.gallery), "pending": len(self.pending), "removed": removed,
                "missing_templates": len(self.missing_templates)}

    def _load(self, profile_ids: list[uuid.UUID]) -> None:
        templates, missing = {}, []
        for pid in profile_ids:
            try:
                meta, emb = self.store.load(pid)
            except BiometricStoreError:
                missing.append(str(pid))  # enrolled on another engine instance
                continue
            emp = uuid.UUID(meta["employee_id"])
            templates[emp] = emb if emp not in templates else np.vstack([templates[emp], emb])
        self.missing_templates = missing
        self.gallery.replace(templates)
