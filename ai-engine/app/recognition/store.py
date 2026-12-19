"""Encrypted face-template store.

Templates (embeddings) are written only to DATA_DIR/biometrics, encrypted with Fernet
(DATA_ENCRYPTION_KEY). Raw face images are never stored. The backend receives only an
opaque reference: engine://<engine-name>/<profile-id>.
"""

import io
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from cryptography.fernet import Fernet, InvalidToken


class BiometricStoreError(Exception):
    pass


class BiometricStore:
    def __init__(self, directory: Path, key: str, engine_name: str):
        if not key:
            raise BiometricStoreError("DATA_ENCRYPTION_KEY is required for face recognition")
        try:
            self._fernet = Fernet(key.encode())
        except (ValueError, TypeError) as exc:
            raise BiometricStoreError("DATA_ENCRYPTION_KEY is not a valid Fernet key") from exc
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.directory, 0o700)  # effective on POSIX; on Windows rely on folder ACLs
        except OSError:
            pass
        self.engine_name = engine_name

    def _path(self, profile_id: uuid.UUID) -> Path:
        return self.directory / f"{uuid.UUID(str(profile_id))}.tpl"

    def reference(self, profile_id: uuid.UUID) -> str:
        return f"engine://{self.engine_name}/{profile_id}"

    def save(self, profile_id: uuid.UUID, employee_id: uuid.UUID, embeddings: np.ndarray, model: str) -> str:
        buf = io.BytesIO()
        np.save(buf, embeddings.astype(np.float32), allow_pickle=False)
        header = json.dumps({"profile_id": str(profile_id), "employee_id": str(employee_id), "model": model,
                             "created_at": datetime.now(UTC).isoformat()}).encode()
        token = self._fernet.encrypt(header + b"\n" + buf.getvalue())
        tmp = self._path(profile_id).with_suffix(".tmp")
        tmp.write_bytes(token)
        tmp.replace(self._path(profile_id))
        return self.reference(profile_id)

    def load(self, profile_id: uuid.UUID) -> tuple[dict, np.ndarray]:
        path = self._path(profile_id)
        if not path.exists():
            raise BiometricStoreError(f"no local template for profile {profile_id}")
        try:
            raw = self._fernet.decrypt(path.read_bytes())
        except InvalidToken as exc:
            raise BiometricStoreError("template could not be decrypted (wrong key?)") from exc
        header, _, body = raw.partition(b"\n")
        return json.loads(header), np.load(io.BytesIO(body), allow_pickle=False)

    def exists(self, profile_id: uuid.UUID) -> bool:
        return self._path(profile_id).exists()

    def delete(self, profile_id: uuid.UUID) -> bool:
        path = self._path(profile_id)
        if path.exists():
            path.unlink()
            return True
        return False

    def profile_ids(self) -> list[uuid.UUID]:
        out = []
        for p in self.directory.glob("*.tpl"):
            try:
                out.append(uuid.UUID(p.stem))
            except ValueError:
                continue
        return out
