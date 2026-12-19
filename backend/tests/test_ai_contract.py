"""Backend features used by the AI engine: camera geometry, zones list, evidence upload, review hint."""

import io
import uuid

from app.models import DetectionEvent
from tests.conftest import event_payload, minutes_ago, send

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


def _geometry(zones):
    return {
        "zone_regions": [
            {"zone_id": str(zones["work"].id), "polygon": [[0.1, 0.1], [0.6, 0.1], [0.6, 0.9], [0.1, 0.9]]},
            {"zone_id": str(zones["break"].id), "polygon": [[0.6, 0.1], [0.95, 0.1], [0.95, 0.9]]},
        ],
        "crossing_lines": [
            {"line_id": "gate", "name": "Main gate", "start": [0.0, 0.5], "end": [1.0, 0.5],
             "entry_side": "left", "zone_id": str(zones["gate"].id)},
        ],
    }


def test_camera_geometry_is_validated_versioned_and_served(client, admin, api_key, camera, zones):
    v0 = client.get(f"/api/v1/cameras/{camera.id}", headers=admin).json()["config_version"]
    r = client.patch(f"/api/v1/cameras/{camera.id}", headers=admin, json=_geometry(zones))
    assert r.status_code == 200, r.text
    assert r.json()["config_version"] == v0 + 1
    assert len(r.json()["zone_regions"]) == 2

    [cfg] = client.get("/api/v1/internal/cameras/config", headers=api_key).json()
    region = cfg["zone_regions"][0]
    assert region["zone_name"] == "Main Workspace" and region["zone_type"] == "MAIN_WORKSPACE"
    assert cfg["crossing_lines"][0]["entry_side"] == "left"

    # a zone deactivated later is dropped from the engine config
    client.patch(f"/api/v1/zones/{zones['break'].id}", headers=admin, json={"is_active": False})
    [cfg] = client.get("/api/v1/internal/cameras/config", headers=api_key).json()
    assert [r["zone_name"] for r in cfg["zone_regions"]] == ["Main Workspace"]


def test_camera_geometry_rejects_invalid_input(client, admin, camera, zones):
    url = f"/api/v1/cameras/{camera.id}"
    out_of_range = {"zone_regions": [{"zone_id": str(zones["work"].id), "polygon": [[0, 0], [1.5, 0], [1, 1]]}]}
    too_few = {"zone_regions": [{"zone_id": str(zones["work"].id), "polygon": [[0, 0], [1, 0]]}]}
    unknown_zone = {"zone_regions": [{"zone_id": str(uuid.uuid4()), "polygon": [[0, 0], [1, 0], [1, 1]]}]}
    degenerate = {"crossing_lines": [{"line_id": "a", "start": [0.5, 0.5], "end": [0.5, 0.5], "entry_side": "left"}]}
    dup = {"crossing_lines": [{"line_id": "a", "start": [0, 0.5], "end": [1, 0.5], "entry_side": "left"}] * 2}
    for body in (out_of_range, too_few, unknown_zone, degenerate, dup):
        assert client.patch(url, headers=admin, json=body).status_code == 422, body


def test_internal_zones_list(client, api_key, zones):
    r = client.get("/api/v1/internal/zones", headers=api_key)
    assert r.status_code == 200
    assert {z["name"] for z in r.json()} == {"Main Gate", "Main Workspace", "Break Area", "Server Room"}
    assert client.get("/api/v1/internal/zones").status_code == 401


def test_evidence_upload_then_signed_download(client, admin, api_key, camera):
    r = client.post("/api/v1/internal/evidence", headers=api_key, data={"camera_id": str(camera.id)},
                    files={"file": ("snap.jpg", io.BytesIO(JPEG), "image/jpeg")})
    assert r.status_code == 200, r.text
    ref = r.json()["evidence_ref"]
    assert ref.startswith(f"{camera.id}/") and ".." not in ref
    ev = send(client, api_key, camera, "UNKNOWN_PERSON", minutes_ago(1), evidence_reference=ref)
    link = client.post(f"/api/v1/events/{ev['id']}/evidence-link", headers=admin).json()
    assert client.get(link["url"]).content == JPEG


def test_evidence_upload_rejects_non_images(client, api_key, camera):
    for content in (b"not an image", b"\x00\x00\x00\x18ftypmp42video"):
        r = client.post("/api/v1/internal/evidence", headers=api_key, data={"camera_id": str(camera.id)},
                        files={"file": ("x.jpg", io.BytesIO(content), "image/jpeg")})
        assert r.status_code == 422
    r = client.post("/api/v1/internal/evidence", headers=api_key, data={"camera_id": str(uuid.uuid4())},
                    files={"file": ("x.jpg", io.BytesIO(JPEG), "image/jpeg")})
    assert r.status_code == 404


def test_engine_review_hint_forces_pending_review(client, api_key, camera, employee, db):
    body = event_payload(camera, "ENTRY_DETECTED", minutes_ago(1), employee, confidence=0.99,
                         review_status="PENDING_REVIEW", metadata={"direction_certainty": "LOW"})
    r = client.post("/api/v1/internal/events", headers=api_key, json=body).json()
    assert r["review_status"] == "PENDING_REVIEW"
    ev = db.get(DetectionEvent, uuid.UUID(r["id"]))
    assert ev.employee_id is None and ev.reported_employee_id == employee.id
    # a hint of AUTO never bypasses the backend's own rules
    low = event_payload(camera, "ENTRY_DETECTED", minutes_ago(1), employee, identity_confidence=0.5,
                        review_status="AUTO")
    assert client.post("/api/v1/internal/events", headers=api_key, json=low).json()["review_status"] == "PENDING_REVIEW"
    bad = event_payload(camera, "ENTRY_DETECTED", minutes_ago(1), employee, review_status="VERIFIED")
    assert client.post("/api/v1/internal/events", headers=api_key, json=bad).status_code == 422
