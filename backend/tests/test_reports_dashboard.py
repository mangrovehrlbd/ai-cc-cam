"""Reports, exports, dashboard metrics, WebSocket feed, evidence access and platform behaviour."""

import io
import uuid
from pathlib import Path

import pytest
from openpyxl import load_workbook

from app.core.config import settings
from app.services.realtime import manager
from tests.conftest import local_dt, make_employee, minutes_ago, send

D = (2026, 12, 10)


@pytest.fixture
def day_activity(client, api_key, camera, employee, zones):
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 9), employee)
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 12), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 12, 45), employee)
    send(client, api_key, camera, "ZONE_ENTERED", local_dt(*D, 13), employee, zone_id=zones["break"].id)
    send(client, api_key, camera, "ZONE_EXITED", local_dt(*D, 13, 25), employee, zone_id=zones["break"].id)
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 18), employee)   # goes home
    send(client, api_key, camera, "UNKNOWN_PERSON", local_dt(*D, 15), confidence=0.9)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 16), employee, identity_confidence=0.4)
    return employee


def test_daily_movement_report(client, admin, day_activity):
    r = client.get("/api/v1/reports/movement", headers=admin, params={"period": "daily", "date": "2026-12-10"})
    assert r.status_code == 200
    rep = r.json()
    [row] = rep["rows"]
    assert (row["entries"], row["exits"]) == (2, 2)
    assert row["outside_sessions"] == 1
    assert row["outside_minutes"] == 45.0          # end-of-day departure excluded
    assert row["break_minutes"] == 25.0
    assert rep["summary"]["employees"] == 1
    assert any("not proof" in n for n in rep["notes"])


def test_weekly_monthly_and_custom_periods(client, admin, day_activity):
    w = client.get("/api/v1/reports/movement", headers=admin, params={"period": "weekly", "date": "2026-12-10"}).json()
    assert w["period"] == "2026-12-07 to 2026-12-13"
    m = client.get("/api/v1/reports/movement", headers=admin, params={"period": "monthly", "date": "2026-12-10"}).json()
    assert m["period"] == "2026-12-01 to 2026-12-31" and m["rows"][0]["outside_minutes"] == 45.0
    bad = client.get("/api/v1/reports/movement", headers=admin,
                     params={"period": "custom", "start_date": "2026-12-10", "end_date": "2026-12-01"})
    assert bad.status_code == 422


def test_other_reports(client, admin, day_activity, zones):
    p = {"period": "daily", "date": "2026-12-10"}
    ee = client.get("/api/v1/reports/entry-exit", headers=admin, params=p).json()
    assert ee["summary"] == {"entries": 2, "exits": 2}
    ee_all = client.get("/api/v1/reports/entry-exit", headers=admin, params={**p, "include_unverified": True}).json()
    assert ee_all["summary"]["entries"] == 3

    od = client.get("/api/v1/reports/outside-duration", headers=admin, params=p).json()
    assert od["rows"][0]["total_minutes"] == 45.0 and od["rows"][0]["end_of_day_departures"] == 1

    zd = client.get("/api/v1/reports/zone-duration", headers=admin, params=p).json()
    assert [(r["zone"], r["total_minutes"]) for r in zd["rows"]] == [("Break Area", 25.0)]

    br = client.get("/api/v1/reports/break-movement", headers=admin, params=p).json()
    assert br["rows"][0]["over_limit"] is True    # 25 min > 20 min zone limit

    ca = client.get("/api/v1/reports/camera-activity", headers=admin, params=p).json()
    assert ca["rows"][0]["unknown_persons"] == 1 and ca["rows"][0]["pending_review"] == 1

    ud = client.get("/api/v1/reports/unknown-detections", headers=admin, params=p).json()
    assert ud["summary"] == {"unknown_person_events": 1, "pending_review": 1}


def test_excel_and_pdf_export(client, admin, day_activity):
    x = client.get("/api/v1/reports/movement", headers=admin,
                   params={"period": "daily", "date": "2026-12-10", "format": "xlsx"})
    assert x.status_code == 200
    assert x.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "attachment" in x.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(x.content))
    ws = wb.active
    values = [c.value for row in ws.iter_rows() for c in row]
    assert "Employee ID" in values and "E-100" in values

    p = client.get("/api/v1/reports/camera-activity", headers=admin,
                   params={"period": "daily", "date": "2026-12-10", "format": "pdf"})
    assert p.status_code == 200 and p.content[:5] == b"%PDF-"


def test_excel_formula_injection_is_neutralised(client, admin, db, api_key, camera):
    make_employee(db, "X-1", full_name="=HYPERLINK(\"http://evil\")")
    x = client.get("/api/v1/reports/movement", headers=admin, params={"format": "xlsx"})
    ws = load_workbook(io.BytesIO(x.content)).active
    names = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str) and "HYPERLINK" in c.value]
    assert names and all(n.startswith("'") for n in names)


def test_dashboard_summary_live(client, admin, api_key, camera, db):
    a, b, c = (make_employee(db, f"L-{i}") for i in range(3))
    send(client, api_key, camera, "ENTRY_DETECTED", minutes_ago(30), a)
    send(client, api_key, camera, "ENTRY_DETECTED", minutes_ago(29), b)
    send(client, api_key, camera, "EXIT_DETECTED", minutes_ago(5), b)
    s = client.get("/api/v1/dashboard/summary", headers=admin).json()
    assert s["employees"] == {"total_registered": 3, "active": 3, "currently_inside": 1,
                              "currently_outside": 1, "unknown_or_not_arrived": 1}
    assert s["today"]["entries"] == 2 and s["today"]["exits"] == 1
    assert s["cameras"]["total"] == 1
    recent = client.get("/api/v1/dashboard/recent-events", headers=admin, params={"limit": 2}).json()
    assert len(recent) == 2


def test_websocket_receives_live_events(client, admin, api_key, camera, employee):
    token = admin["Authorization"].split()[1]
    with client.websocket_connect("/api/v1/ws/dashboard") as ws:
        ws.send_json({"token": token})
        assert ws.receive_json()["type"] == "connection.ready"
        send(client, api_key, camera, "EXIT_DETECTED", minutes_ago(1), employee)
        types = set()
        for _ in range(3):
            types.add(ws.receive_json()["type"])
        assert {"detection_event.created", "presence.changed", "movement_session.updated"} <= types
    assert manager.connection_count == 0


def test_websocket_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/ws/dashboard?token=bad") as ws:
            ws.receive_json()


def test_evidence_is_served_only_via_signed_link(client, admin, api_key, camera, db):
    root = Path(settings.EVIDENCE_DIR)
    (root / "cam1").mkdir(parents=True, exist_ok=True)
    (root / "cam1" / "snap.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 32)
    ev = send(client, api_key, camera, "UNKNOWN_PERSON", minutes_ago(1), evidence_ref="cam1/snap.jpg")
    link = client.post(f"/api/v1/events/{ev['id']}/evidence-link", headers=admin)
    assert link.status_code == 200
    url = link.json()["url"]
    assert client.get(url).status_code == 200
    assert client.get("/api/v1/evidence/not-a-token").status_code == 401
    # access tokens cannot be used as evidence tokens
    assert client.get(f"/api/v1/evidence/{admin['Authorization'].split()[1]}").status_code == 401
    actions = [a["action"] for a in client.get("/api/v1/audit-logs", headers=admin).json()["items"]]
    assert "evidence.download" in actions and "evidence.link_issued" in actions


def test_error_format_security_headers_and_request_id(client, admin):
    r = client.get(f"/api/v1/employees/{uuid.uuid4()}", headers={**admin, "X-Request-ID": "abc123"})
    assert r.status_code == 404
    assert r.json()["error"] == {"code": "NOT_FOUND", "message": "Employee not found", "details": None,
                                 "request_id": "abc123"}
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["Cache-Control"] == "no-store"
    v = client.get("/api/v1/employees", headers=admin, params={"page_size": 1000})
    assert v.status_code == 422 and v.json()["error"]["code"] == "VALIDATION_ERROR"


def test_cors_only_allows_configured_origins(client):
    ok = client.options("/api/v1/auth/login", headers={"Origin": settings.CORS_ORIGINS[0],
                                                       "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == settings.CORS_ORIGINS[0]
    bad = client.options("/api/v1/auth/login", headers={"Origin": "https://evil.example",
                                                        "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers


def test_ai_processing_status_and_health(client, admin, api_key):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/health/ready").json()["database"] == "ok"
    r = client.post("/api/v1/internal/status", headers=api_key,
                    json={"state": "RUNNING", "engine_version": "0.1.0", "queue_depth": 3})
    assert r.status_code == 200
    [st] = client.get("/api/v1/ai-service/status", headers=admin).json()
    assert st["status"]["state"] == "RUNNING" and st["is_stale"] is False


def test_service_key_rotation_and_deactivation(client, admin):
    created = client.post("/api/v1/service-clients", headers=admin, json={"name": "edge-1"}).json()
    key = {"X-API-Key": created["api_key"]}
    assert client.post("/api/v1/internal/status", headers=key, json={"state": "RUNNING"}).status_code == 200
    rotated = client.post(f"/api/v1/service-clients/{created['id']}/rotate-key", headers=admin).json()
    assert client.post("/api/v1/internal/status", headers=key, json={"state": "RUNNING"}).status_code == 401
    new_key = {"X-API-Key": rotated["api_key"]}
    client.post(f"/api/v1/service-clients/{created['id']}/deactivate", headers=admin)
    assert client.post("/api/v1/internal/status", headers=new_key, json={"state": "RUNNING"}).status_code == 401
    listed = client.get("/api/v1/service-clients", headers=admin).json()
    assert "api_key" not in listed[0] and "key_hash" not in listed[0]


def test_retention_purge(client, admin, api_key, camera, db):
    from datetime import timedelta

    from app.models import DetectionEvent
    from app.utils.time import utcnow

    send(client, api_key, camera, "PERSON_DETECTED", utcnow() - timedelta(days=400))
    send(client, api_key, camera, "PERSON_DETECTED", minutes_ago(1))
    result = client.post("/api/v1/maintenance/purge", headers=admin).json()
    assert result["detection_events"] == 1
    db.expire_all()
    assert db.query(DetectionEvent).count() == 1
