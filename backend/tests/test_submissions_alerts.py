"""Outside-movement submissions vs CCTV, alerts, periodic monitoring and settings."""

from datetime import timedelta

from app.models import Camera
from app.models.enums import CameraStatus, RoleName
from app.services import monitoring_service
from app.utils.time import utcnow
from tests.conftest import auth_headers, make_employee, make_user, minutes_ago, send


def _submit(client, headers, minutes_from_now_departure, minutes_from_now_return, category="CLIENT_MEETING",
            employee_id=None):
    now = utcnow()
    body = {
        "category": category,
        "reason": "Meeting with client",
        "destination": "Gulshan office",
        "departure_at": (now + timedelta(minutes=minutes_from_now_departure)).isoformat(),
        "expected_return_at": (now + timedelta(minutes=minutes_from_now_return)).isoformat(),
    }
    if employee_id:
        body["employee_id"] = str(employee_id)
    return client.post("/api/v1/submissions", headers=headers, json=body)


def _employee_login(client, db, employee, email="emp@test.io"):
    make_user(db, email, RoleName.EMPLOYEE, employee_id=employee.id)
    return auth_headers(client, email)


def test_employee_self_service_and_isolation(client, db, employee, supervisor):
    other = make_employee(db, "E-999")
    me = _employee_login(client, db, employee)
    r = _submit(client, me, 30, 90)
    assert r.status_code == 201, r.text
    assert r.json()["employee_id"] == str(employee.id) and r.json()["match_status"] == "NOT_STARTED"
    # cannot submit for someone else
    assert _submit(client, me, 30, 90, employee_id=other.id).status_code == 403
    # supervisor (create_any) can submit on behalf
    other_sub = _submit(client, supervisor, 30, 90, employee_id=other.id).json()
    # isolation
    mine = client.get("/api/v1/submissions", headers=me).json()
    assert mine["total"] == 1
    assert client.get(f"/api/v1/submissions/{other_sub['id']}", headers=me).status_code == 403
    assert client.get("/api/v1/submissions", headers=supervisor).json()["total"] == 2
    # validation
    assert _submit(client, me, 90, 30).status_code == 422


def test_matched_submission(client, db, api_key, camera, employee, supervisor):
    sub = _submit(client, supervisor, -60, -20, employee_id=employee.id).json()
    assert sub["match_status"] == "NO_EXIT_DETECTED"
    send(client, api_key, camera, "EXIT_DETECTED", minutes_ago(58), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", minutes_ago(25), employee)
    r = client.get(f"/api/v1/submissions/{sub['id']}", headers=supervisor).json()
    assert r["match_status"] == "MATCHED"
    assert r["matched_session_id"] is not None
    assert abs(r["comparison_details"]["departure_deviation_minutes"] - 2) < 0.2


def test_late_break_return_raises_review_indicator(client, db, api_key, camera, employee, supervisor):
    sub = _submit(client, supervisor, -60, -30, category="PERSONAL_BREAK", employee_id=employee.id).json()
    send(client, api_key, camera, "EXIT_DETECTED", minutes_ago(59), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", minutes_ago(2), employee)
    r = client.get(f"/api/v1/submissions/{sub['id']}", headers=supervisor).json()
    assert r["match_status"] == "LATE_RETURN"
    alerts = client.get("/api/v1/alerts", headers=supervisor,
                        params={"alert_type": "POSSIBLE_LATE_BREAK_RETURN"}).json()
    assert alerts["total"] == 1 and alerts["items"][0]["submission_id"] == sub["id"]


def test_out_as_planned_suppresses_prolonged_outside(client, db, api_key, camera, employee, admin):
    client.patch("/api/v1/settings", headers=admin, json={"values": {"prolonged_outside_minutes": 1}})
    sub = _submit(client, admin, -5, 60, employee_id=employee.id).json()
    send(client, api_key, camera, "EXIT_DETECTED", minutes_ago(4), employee)
    assert client.get(f"/api/v1/submissions/{sub['id']}", headers=admin).json()["match_status"] == "OUT_AS_PLANNED"
    other = make_employee(db, "E-300")
    send(client, api_key, camera, "EXIT_DETECTED", minutes_ago(4), other)
    result = client.post("/api/v1/maintenance/run-checks", headers=admin).json()
    assert result["prolonged_outside_alerts"] == 1
    alerts = client.get("/api/v1/alerts", headers=admin, params={"alert_type": "PROLONGED_OUTSIDE"}).json()
    assert [a["employee_id"] for a in alerts["items"]] == [str(other.id)]
    # running checks again does not duplicate
    assert client.post("/api/v1/maintenance/run-checks", headers=admin).json()["prolonged_outside_alerts"] == 0


def test_review_and_cancel_rules(client, db, employee, supervisor):
    sup_emp = make_employee(db, "SUP-1")
    make_user(db, "sup2@test.io", RoleName.SUPERVISOR, employee_id=sup_emp.id)
    sup2 = auth_headers(client, "sup2@test.io")
    own = _submit(client, sup2, 10, 60).json()
    assert client.post(f"/api/v1/submissions/{own['id']}/review", headers=sup2,
                       json={"decision": "APPROVED"}).status_code == 403
    r = client.post(f"/api/v1/submissions/{own['id']}/review", headers=supervisor, json={"decision": "APPROVED"})
    assert r.json()["status"] == "APPROVED"
    assert client.patch(f"/api/v1/submissions/{own['id']}", headers=sup2, json={"reason": "x"}).status_code == 422
    c = client.post(f"/api/v1/submissions/{own['id']}/cancel", headers=sup2).json()
    assert (c["status"], c["match_status"]) == ("CANCELLED", "NOT_APPLICABLE")


def test_break_area_overstay_and_designated_zone_absence(client, db, api_key, camera, zones, admin):
    client.patch("/api/v1/settings", headers=admin, json={"values": {"designated_zone_absence_minutes": 5}})
    emp = make_employee(db, "Z-1", designated_zone_id=zones["work"].id)
    send(client, api_key, camera, "ENTRY_DETECTED", minutes_ago(40), emp)
    send(client, api_key, camera, "ZONE_ENTERED", minutes_ago(30), emp, zone_id=zones["break"].id)  # limit 20
    result = client.post("/api/v1/maintenance/run-checks", headers=admin).json()
    assert result["zone_dwell_alerts"] == 1
    assert result["designated_zone_absence_alerts"] == 1
    types = {a["alert_type"] for a in client.get("/api/v1/alerts", headers=admin).json()["items"]}
    assert {"POSSIBLE_LATE_BREAK_RETURN", "PROLONGED_ZONE_ABSENCE"} <= types


def test_stale_camera_heartbeat_marks_offline(db, camera, client, admin):
    camera.connection_status = CameraStatus.ONLINE
    camera.last_heartbeat_at = utcnow() - timedelta(minutes=10)
    db.commit()
    result = monitoring_service.run_checks(db)
    assert result["cameras_marked_offline"] == 1
    db.expire_all()
    assert db.get(Camera, camera.id).connection_status == CameraStatus.OFFLINE


def test_alert_review_workflow(client, api_key, camera, supervisor):
    send(client, api_key, camera, "UNKNOWN_PERSON", minutes_ago(1), confidence=0.9)
    alert = client.get("/api/v1/alerts", headers=supervisor, params={"active_only": True}).json()["items"][0]
    assert client.post(f"/api/v1/alerts/{alert['id']}/review", headers=supervisor,
                       json={"status": "OPEN"}).status_code == 422
    r = client.post(f"/api/v1/alerts/{alert['id']}/review", headers=supervisor,
                    json={"status": "DISMISSED", "note": "Visitor with escort"})
    assert r.json()["status"] == "DISMISSED" and r.json()["reviewed_by_id"]
    assert client.get("/api/v1/alerts", headers=supervisor, params={"active_only": True}).json()["total"] == 0


def test_settings_are_validated(client, admin, supervisor):
    settings = {s["key"]: s for s in client.get("/api/v1/settings", headers=supervisor).json()}
    assert settings["face_match_min_confidence"]["value"] == 0.8
    assert client.patch("/api/v1/settings", headers=supervisor,
                        json={"values": {"frequent_exit_count": 3}}).status_code == 403
    for bad in ({"nope": 1}, {"frequent_exit_count": 0}, {"face_match_min_confidence": 0.1},
                {"phone_activity_alerts_enabled": "yes"}, {"frequent_exit_count": 2.5}):
        assert client.patch("/api/v1/settings", headers=admin, json={"values": bad}).status_code == 422, bad
    r = client.patch("/api/v1/settings", headers=admin, json={"values": {"face_match_min_confidence": 0.9}})
    assert {s["key"]: s["value"] for s in r.json()}["face_match_min_confidence"] == 0.9


def test_threshold_change_affects_identity_decision(client, api_key, camera, employee, admin):
    client.patch("/api/v1/settings", headers=admin, json={"values": {"face_match_min_confidence": 0.95}})
    r = send(client, api_key, camera, "FACE_RECOGNIZED", minutes_ago(1), employee, confidence=0.9)
    assert r["review_status"] == "PENDING_REVIEW"


def test_phone_activity_indicator_is_opt_in(client, api_key, camera, employee, admin):
    send(client, api_key, camera, "POSSIBLE_PHONE_ACTIVITY", minutes_ago(3), employee, confidence=0.95)
    assert client.get("/api/v1/alerts", headers=admin).json()["total"] == 0
    client.patch("/api/v1/settings", headers=admin, json={"values": {"phone_activity_alerts_enabled": True}})
    send(client, api_key, camera, "POSSIBLE_PHONE_ACTIVITY", minutes_ago(2), employee, confidence=0.95)
    [a] = client.get("/api/v1/alerts", headers=admin).json()["items"]
    assert a["severity"] == "LOW" and "unverified" in a["message"]
