"""Employees, departments, zones, cameras and face enrolment."""

import io

from app.models import Camera, EmployeeFaceProfile
from app.models.enums import FaceProfileStatus
from tests.conftest import make_employee

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def test_employee_crud_search_pagination(client, admin):
    dept = client.post("/api/v1/departments", headers=admin, json={"name": "Operations", "code": "ops"}).json()
    assert dept["code"] == "OPS"
    for i in range(7):
        r = client.post("/api/v1/employees", headers=admin, json={
            "employee_code": f"E-{i:03d}", "full_name": f"Person {i}", "department_id": dept["id"],
            "designation": "Officer", "email": f"p{i}@corp.io"})
        assert r.status_code == 201, r.text
    dup = client.post("/api/v1/employees", headers=admin, json={"employee_code": "E-001", "full_name": "Dup"})
    assert dup.status_code == 409

    page = client.get("/api/v1/employees", headers=admin, params={"page_size": 3, "page": 2}).json()
    assert page["total"] == 7 and page["pages"] == 3 and len(page["items"]) == 3

    found = client.get("/api/v1/employees", headers=admin, params={"q": "person 4"}).json()
    assert found["total"] == 1 and found["items"][0]["employee_code"] == "E-004"
    # LIKE wildcards are escaped (no SQL wildcard injection)
    assert client.get("/api/v1/employees", headers=admin, params={"q": "%"}).json()["total"] == 0

    emp_id = found["items"][0]["id"]
    r = client.patch(f"/api/v1/employees/{emp_id}", headers=admin, json={"designation": "Lead"})
    assert r.json()["designation"] == "Lead"
    r = client.post(f"/api/v1/employees/{emp_id}/deactivate", headers=admin)
    assert r.json()["status"] == "INACTIVE"
    active = client.get("/api/v1/employees", headers=admin, params={"status": "ACTIVE"}).json()
    assert active["total"] == 6


def test_dashboard_counts_are_dynamic(client, admin, db):
    assert client.get("/api/v1/dashboard/summary", headers=admin).json()["employees"]["total_registered"] == 0
    for i in range(3):
        make_employee(db, f"D-{i}")
    s = client.get("/api/v1/dashboard/summary", headers=admin).json()
    assert s["employees"]["total_registered"] == 3
    assert s["employees"]["unknown_or_not_arrived"] == 3


def test_profile_photo_upload_validation(client, admin, employee):
    bad = client.put(f"/api/v1/employees/{employee.id}/photo", headers=admin,
                     files={"file": ("x.png", io.BytesIO(b"<script>alert(1)</script>"), "image/png")})
    assert bad.status_code == 422
    ok = client.put(f"/api/v1/employees/{employee.id}/photo", headers=admin,
                    files={"file": ("x.png", io.BytesIO(PNG), "image/png")})
    assert ok.status_code == 200 and ok.json()["has_profile_photo"] is True
    r = client.get(f"/api/v1/employees/{employee.id}/photo", headers=admin)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_face_enrolment_requires_consent_and_hides_references(client, admin, api_key, db):
    emp = make_employee(db, "F-1", enrolled=False)
    r = client.post(f"/api/v1/employees/{emp.id}/face-profiles", headers=admin, json={"consent_obtained": False})
    assert r.status_code == 422
    r = client.post(f"/api/v1/employees/{emp.id}/face-profiles", headers=admin,
                    json={"consent_obtained": True, "consent_document_ref": "HR/2026/14"})
    assert r.status_code == 201
    profile_id = r.json()["id"]
    again = client.post(f"/api/v1/employees/{emp.id}/face-profiles", headers=admin, json={"consent_obtained": True})
    assert again.status_code == 409

    # AI engine sees the pending work item and reports the result
    items = client.get("/api/v1/internal/enrollments", headers=api_key).json()
    assert [i["profile_id"] for i in items] == [profile_id]
    r = client.post(f"/api/v1/internal/enrollments/{profile_id}/result", headers=api_key,
                    json={"success": True, "reference": "vault://faces/abc", "model_name": "arcface",
                          "quality_score": 0.91})
    assert r.status_code == 200
    stored = db.get(EmployeeFaceProfile, __import__("uuid").UUID(profile_id))
    db.refresh(stored)
    assert stored.status == FaceProfileStatus.ENROLLED
    assert stored.reference_encrypted and "vault://" not in stored.reference_encrypted  # encrypted at rest

    listed = client.get(f"/api/v1/employees/{emp.id}/face-profiles", headers=admin).json()
    assert listed[0]["has_reference"] is True and "reference" not in listed[0]
    assert client.get("/api/v1/internal/enrollments", headers=api_key).json()[0]["reference"] == "vault://faces/abc"

    client.post(f"/api/v1/face-profiles/{profile_id}/revoke", headers=admin, json={"reason": "consent withdrawn"})
    assert client.get("/api/v1/internal/enrollments", headers=api_key).json() == []


def test_zone_management(client, admin):
    r = client.post("/api/v1/zones", headers=admin, json={"name": "Lab", "zone_type": "CUSTOM", "is_restricted": True})
    assert r.status_code == 201
    assert client.post("/api/v1/zones", headers=admin, json={"name": "Lab", "zone_type": "CUSTOM"}).status_code == 409
    assert client.post("/api/v1/zones", headers=admin, json={"name": "X", "zone_type": "NOPE"}).status_code == 422
    zid = r.json()["id"]
    assert client.patch(f"/api/v1/zones/{zid}", headers=admin, json={"is_active": False}).json()["is_active"] is False
    assert all(z["id"] != zid for z in client.get("/api/v1/zones", headers=admin).json())
    assert "BREAK_AREA" in client.get("/api/v1/zones/types", headers=admin).json()


def test_camera_credentials_never_exposed(client, admin, api_key, db, zones, caplog):
    secret = "S3cr3t:P@ss/word"
    r = client.post("/api/v1/cameras", headers=admin, json={
        "name": "Gate IP", "camera_type": "IP_CAMERA", "rtsp_host": "10.0.0.5", "rtsp_port": 554,
        "rtsp_path": "Streaming/Channels/101", "rtsp_username": "viewer", "rtsp_password": secret,
        "zone_id": str(zones["gate"].id), "direction": "BIDIRECTIONAL", "onvif_supported": True,
        "onvif_metadata": {"manufacturer": "Hikvision", "profiles": ["Profile S"]}})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["has_rtsp_password"] is True
    assert secret not in r.text
    cam_id = body["id"]
    assert secret not in client.get(f"/api/v1/cameras/{cam_id}", headers=admin).text
    assert secret not in client.get("/api/v1/cameras", headers=admin).text
    stored = db.get(Camera, __import__("uuid").UUID(cam_id))
    assert secret not in (stored.rtsp_password_encrypted or "")

    # Only the authenticated AI engine receives the assembled URL (credentials URL-encoded)
    assert client.get("/api/v1/internal/cameras/config").status_code == 401
    configs = client.get("/api/v1/internal/cameras/config", headers=api_key).json()
    url = next(c["stream_url"] for c in configs if c["id"] == cam_id)
    assert url == "rtsp://viewer:S3cr3t%3AP%40ss%2Fword@10.0.0.5:554/Streaming/Channels/101"
    assert secret not in caplog.text

    v1 = body["config_version"]
    r = client.patch(f"/api/v1/cameras/{cam_id}", headers=admin, json={"processing_config": {"fps": 5}})
    assert r.json()["config_version"] == v1 + 1
    r = client.post(f"/api/v1/cameras/{cam_id}/disable", headers=admin)
    assert r.json()["is_enabled"] is False
    assert all(c["id"] != cam_id for c in client.get("/api/v1/internal/cameras/config", headers=api_key).json())


def test_ip_camera_requires_host_and_webcam_requires_source(client, admin):
    assert client.post("/api/v1/cameras", headers=admin, json={"name": "A", "camera_type": "IP_CAMERA"}).status_code == 422
    assert client.post("/api/v1/cameras", headers=admin, json={"name": "B", "camera_type": "WEBCAM"}).status_code == 422
    r = client.post("/api/v1/cameras", headers=admin,
                    json={"name": "Laptop", "camera_type": "WEBCAM", "source_identifier": "0", "is_test_device": True})
    assert r.status_code == 201


def test_camera_health_offline_alert_and_auto_resolve(client, admin, api_key, camera):
    url = f"/api/v1/internal/cameras/{camera.id}/health"
    assert client.post(url, headers=api_key, json={"status": "ONLINE", "fps": 12.5}).status_code == 200
    client.post(url, headers=api_key, json={"status": "OFFLINE", "message": "RTSP timeout"})
    alerts = client.get("/api/v1/alerts", headers=admin, params={"alert_type": "CAMERA_DISCONNECTED"}).json()
    assert alerts["total"] == 1 and alerts["items"][0]["status"] == "OPEN"
    client.post(url, headers=api_key, json={"status": "OFFLINE"})  # no duplicate alert
    client.post(url, headers=api_key, json={"status": "ONLINE"})
    alerts = client.get("/api/v1/alerts", headers=admin, params={"alert_type": "CAMERA_DISCONNECTED"}).json()
    assert alerts["total"] == 1 and alerts["items"][0]["status"] == "RESOLVED"
    health = client.get(f"/api/v1/cameras/{camera.id}/health", headers=admin).json()
    assert health["connection_status"] == "ONLINE"
