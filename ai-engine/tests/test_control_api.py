import time

import pytest
import yaml
from fastapi.testclient import TestClient

from app.api.control import create_control_app
from app.pipeline.manager import EngineManager
from tests.conftest import CAM_ID, ScriptedDetector, make_settings
from tests.test_capture_store_sync import Opener, wait_for

KEY = "control-test-key-1234567890"


@pytest.fixture
def manager(tmp_path):
    cfg = tmp_path / "cams.yaml"
    cfg.write_text(yaml.safe_dump({"cameras": [{
        "id": str(CAM_ID), "name": "fake", "camera_type": "WEBCAM", "source_identifier": "0",
        "processing_config": {"fps": 20}}]}))
    s = make_settings(tmp_path, CONFIG_SOURCE="file", LOCAL_CONFIG_PATH=cfg, CONTROL_API_KEY=KEY)
    mgr = EngineManager(s, detector=ScriptedDetector([(0.5, 0.9)]), opener=Opener(fail_first=0))
    mgr.sync_config()
    yield mgr
    for cam_id in list(mgr.processors):
        mgr._stop_processor(cam_id)
    mgr.registry.stop_all()
    mgr.queue.close()


def client(mgr, key=KEY):
    return TestClient(create_control_app(mgr, key))


H = {"X-Control-Key": KEY}


def test_health_is_public_everything_else_needs_key(manager):
    c = client(manager)
    assert c.get("/health").status_code == 200
    assert c.get("/status").status_code == 401
    assert c.get("/status", headers={"X-Control-Key": "wrong"}).status_code == 401
    assert c.get("/status", headers=H).status_code == 200


def test_control_api_disabled_without_key(manager):
    c = client(manager, key="")
    assert c.get("/health").status_code == 200
    assert c.get("/cameras", headers={"X-Control-Key": ""}).status_code == 503


def test_cameras_preview_stop_start_and_test_event(manager):
    c = client(manager)
    cams = c.get("/cameras", headers=H).json()
    assert cams[0]["running"] is True and cams[0]["id"] == str(CAM_ID)
    assert wait_for(lambda: manager.processors[CAM_ID].stats["frames_processed"] > 0)
    r = c.get(f"/cameras/{CAM_ID}/preview.jpg", headers=H)
    assert r.status_code == 200 and r.content[:2] == b"\xff\xd8"
    ev = c.post(f"/cameras/{CAM_ID}/test-event", headers=H, json={"event_type": "PERSON_DETECTED"}).json()
    assert ev["metadata"]["test_event"] is True and ev["review_status"] == "PENDING_REVIEW"
    assert manager.queue.stats()["pending"] >= 1
    assert c.post(f"/cameras/{CAM_ID}/stop", headers=H).json() == {"running": False}
    assert c.post("/sync", headers=H).status_code == 200
    assert CAM_ID not in manager.processors  # manual stop survives config sync
    assert c.post(f"/cameras/{CAM_ID}/start", headers=H).json() == {"running": True}
    assert c.get("/cameras/00000000-0000-4000-8000-000000000000/preview.jpg", headers=H).status_code == 404


def test_status_has_no_secrets(manager):
    c = client(manager)
    body = c.get("/status", headers=H).text
    assert KEY not in body and manager.s.DATA_ENCRYPTION_KEY not in body
    time.sleep(0.1)
    assert c.get("/queue", headers=H).json()["stats"]["dead"] == 0


def test_config_version_change_restarts_camera(manager, tmp_path):
    first = manager.processors[CAM_ID]
    cfg = manager.s.LOCAL_CONFIG_PATH
    data = yaml.safe_load(cfg.read_text())
    data["cameras"][0]["config_version"] = 2
    cfg.write_text(yaml.safe_dump(data))
    result = manager.sync_config()
    assert result["restarted"] == [str(CAM_ID)] and manager.processors[CAM_ID] is not first
    cfg.write_text(yaml.safe_dump({"cameras": []}))
    assert manager.sync_config()["stopped"] == [str(CAM_ID)] and not manager.processors


def test_duplicate_stream_is_not_opened_twice(manager):
    cfg = manager.s.LOCAL_CONFIG_PATH
    data = yaml.safe_load(cfg.read_text())
    data["cameras"].append({**data["cameras"][0], "id": "33333333-3333-4333-8333-333333333333", "name": "dup"})
    cfg.write_text(yaml.safe_dump(data))
    manager.sync_config()
    assert len(manager.processors) == 1 and len(manager.registry) == 1
    assert "already uses this stream" in [c for c in manager.cameras() if c["name"] == "dup"][0]["error"]
