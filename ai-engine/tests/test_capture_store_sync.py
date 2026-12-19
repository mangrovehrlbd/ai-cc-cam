import time
import uuid

import numpy as np
import pytest
from cryptography.fernet import Fernet

from app.backend_client.client import BackendClient, TransientError
from app.backend_client.sync import BackendConfigProvider, EnrollmentSync
from app.camera.capture import CaptureWorker, StreamRegistry, resolve_source
from app.core.logging import RedactCredentialsFilter
from app.recognition.identity import Gallery
from app.recognition.store import BiometricStore, BiometricStoreError
from tests.conftest import camera


class FakeCap:
    def __init__(self, frames_before_failure=5):
        self.left = frames_before_failure
        self.released = False

    def isOpened(self):  # noqa: N802
        return True

    def read(self):
        time.sleep(0.005)
        if self.left <= 0:
            return False, None
        self.left -= 1
        return True, np.zeros((480, 640, 3), np.uint8)

    def release(self):
        self.released = True

    def get(self, prop):
        return 0


class Opener:
    """Fails the first `fail_first` opens, then returns caps that die after a few frames."""

    def __init__(self, fail_first=1):
        self.calls = 0
        self.fail_first = fail_first

    def __call__(self, source, w, h, fps):
        self.calls += 1
        if self.calls <= self.fail_first:
            raise OSError("camera busy")
        return FakeCap()


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_capture_reconnects_after_failures():
    opener = Opener(fail_first=1)
    w = CaptureWorker(0, opener=opener, reconnect_initial=0.05, reconnect_max=0.1, max_read_failures=2)
    w.start()
    try:
        assert wait_for(lambda: w.stats.reconnects >= 1)
        assert w.latest(timeout=1.0) is not None
        assert opener.calls >= 3
    finally:
        w.stop()


def test_capture_reports_disconnect():
    class DeadOpener:
        def __call__(self, *a):
            raise OSError("unreachable")

    w = CaptureWorker("rtsp://u:p@cam/1", opener=DeadOpener(), reconnect_initial=0.05, reconnect_max=0.1)
    w.start()
    try:
        assert wait_for(lambda: w.stats.last_error is not None)
        snap = w.snapshot()
        assert snap["connected"] is False and "rtsp" not in str(snap)
    finally:
        w.stop()


def test_registry_never_opens_a_stream_twice():
    created = []

    def factory(key, source):
        w = CaptureWorker(source, opener=Opener(fail_first=0))
        created.append(w)
        return w

    reg = StreamRegistry(factory)
    a = reg.acquire("local:0", 0)
    b = reg.acquire("local:0", 0)
    assert a is b and len(created) == 1
    reg.release("local:0")
    assert a.running
    reg.release("local:0")
    assert not a.running and len(reg) == 0


def test_resolve_source():
    assert resolve_source("WEBCAM", "0", None) == 0
    assert resolve_source("IP_CAMERA", None, "rtsp://x") == "rtsp://x"
    with pytest.raises(ValueError):
        resolve_source("IP_CAMERA", None, None)


def test_camera_config_repr_hides_stream_url():
    cam = camera(camera_type="IP_CAMERA", stream_url="rtsp://admin:secret@10.0.0.5/1")
    assert "secret" not in repr(cam) and "secret" not in str(cam)


def test_log_filter_redacts_credentials():
    import logging

    rec = logging.LogRecord("x", logging.INFO, "", 0, "open %s", ("rtsp://admin:secret@10.0.0.5/1",), None)
    RedactCredentialsFilter().filter(rec)
    assert "secret" not in rec.getMessage()


def test_biometric_store_is_encrypted_and_key_bound(tmp_path):
    key = Fernet.generate_key().decode()
    store = BiometricStore(tmp_path / "bio", key, "eng")
    pid, emp = uuid.uuid4(), uuid.uuid4()
    emb = np.random.default_rng(0).normal(size=(3, 128)).astype(np.float32)
    ref = store.save(pid, emp, emb, "sface")
    assert ref == f"engine://eng/{pid}"
    raw = (tmp_path / "bio" / f"{pid}.tpl").read_bytes()
    assert emb.tobytes()[:64] not in raw and str(emp).encode() not in raw
    meta, loaded = store.load(pid)
    assert meta["employee_id"] == str(emp) and np.allclose(loaded, emb)
    other = BiometricStore(tmp_path / "bio", Fernet.generate_key().decode(), "eng")
    with pytest.raises(BiometricStoreError):
        other.load(pid)
    with pytest.raises(BiometricStoreError):
        BiometricStore(tmp_path / "x", "", "eng")


class FakeEnrollClient:
    def __init__(self, items):
        self.items = items

    def enrollments(self):
        return self.items


def test_enrollment_sync_loads_enrolled_and_deletes_revoked(tmp_path):
    store = BiometricStore(tmp_path / "bio", Fernet.generate_key().decode(), "eng")
    keep, revoked, pending = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    emp = uuid.uuid4()
    store.save(keep, emp, np.ones((2, 128), np.float32) / np.sqrt(128), "sface")
    store.save(revoked, uuid.uuid4(), np.ones((2, 128), np.float32), "sface")
    items = [{"profile_id": str(keep), "employee_id": str(emp), "employee_code": "E-1", "status": "ENROLLED"},
             {"profile_id": str(pending), "employee_id": str(uuid.uuid4()), "employee_code": "E-2",
              "status": "PENDING"}]
    gallery = Gallery()
    sync = EnrollmentSync(FakeEnrollClient(items), store, gallery)
    result = sync.sync()
    assert result["enrolled"] == 1 and result["removed"] == 1 and result["pending"] == 1
    assert not store.exists(revoked) and store.exists(keep)
    assert sync.labels[emp] == "E-1"


def test_enrollment_sync_keeps_templates_when_backend_unreachable(tmp_path):
    store = BiometricStore(tmp_path / "bio", Fernet.generate_key().decode(), "eng")
    pid = uuid.uuid4()
    store.save(pid, uuid.uuid4(), np.ones((1, 128), np.float32), "sface")

    class Down:
        def enrollments(self):
            raise TransientError("down")

    assert "error" in EnrollmentSync(Down(), store, Gallery()).sync()
    assert store.exists(pid)


def test_config_cache_is_encrypted_and_used_when_backend_down(tmp_path):
    cams = [camera(camera_type="IP_CAMERA", stream_url="rtsp://admin:secret@10.0.0.5/1")]

    class Client:
        fail = False

        def camera_configs(self):
            if self.fail:
                raise TransientError("down")
            return cams

    c = Client()
    key = Fernet.generate_key().decode()
    provider = BackendConfigProvider(c, tmp_path / "cache", key)
    assert provider.fetch() == cams
    assert b"secret" not in (tmp_path / "cache").read_bytes()
    c.fail = True
    assert provider.fetch()[0].stream_url == cams[0].stream_url
    # without a key the cache never contains credentials
    plain = BackendConfigProvider(Client(), tmp_path / "cache2", "")
    plain.fetch()
    assert b"secret" not in (tmp_path / "cache2").read_bytes()


def test_backend_client_maps_status_codes():
    import httpx

    from app.backend_client.client import AuthError, RequestRejected

    def handler(req):
        return {"/api/v1/internal/zones": httpx.Response(503), "/api/v1/internal/enrollments": httpx.Response(403)}.get(
            req.url.path, httpx.Response(404, json={"error": {}}))

    client = BackendClient("http://b", "k", transport=httpx.MockTransport(handler))
    with pytest.raises(TransientError):
        client.zones()
    with pytest.raises(AuthError):
        client.enrollments()
    with pytest.raises(RequestRejected):
        client.camera_configs()
