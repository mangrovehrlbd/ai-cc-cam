"""AI event ingestion, identity safety rules, entry/exit + zone sessions, review and corrections."""

import uuid

from app.models import DetectionEvent, Employee, MovementSession
from app.models.enums import SessionType
from tests.conftest import event_payload, local_dt, make_employee, send

D = (2026, 12, 10)  # a fixed past working day (local time)


def sessions(db, emp, stype=SessionType.OUTSIDE):
    db.expire_all()
    return (db.query(MovementSession).filter_by(employee_id=emp.id, session_type=stype)
            .order_by(MovementSession.created_at).all())


# ---------------------------------------------------------------- ingestion & identity


def test_ingestion_requires_valid_api_key(client, camera):
    body = event_payload(camera, "PERSON_DETECTED", local_dt(*D, 9))
    assert client.post("/api/v1/internal/events", json=body).status_code == 401
    assert client.post("/api/v1/internal/events", json=body, headers={"X-API-Key": "cctv_fake"}).status_code == 401


def test_idempotent_ingestion(client, api_key, camera, employee):
    body = event_payload(camera, "FACE_RECOGNIZED", local_dt(*D, 9), employee)
    r1 = client.post("/api/v1/internal/events", headers=api_key, json=body).json()
    r2 = client.post("/api/v1/internal/events", headers=api_key, json=body).json()
    assert r1["status"] == "created" and r2["status"] == "duplicate" and r1["id"] == r2["id"]


def test_high_confidence_enrolled_match_is_auto_accepted(client, api_key, camera, employee, db):
    r = send(client, api_key, camera, "FACE_RECOGNIZED", local_dt(*D, 9), employee, confidence=0.97)
    assert r["review_status"] == "AUTO_ACCEPTED"
    ev = db.get(DetectionEvent, uuid.UUID(r["id"]))
    assert ev.employee_id == employee.id


def test_uncertain_face_is_never_assigned(client, api_key, camera, employee, db):
    r = send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 9), employee, confidence=0.95,
             identity_confidence=0.55)
    assert r["review_status"] == "PENDING_REVIEW"
    ev = db.get(DetectionEvent, uuid.UUID(r["id"]))
    assert ev.employee_id is None and ev.reported_employee_id == employee.id
    assert ev.event_metadata["review_reason"] == "identity confidence below threshold"
    # no movement effect, no presence change
    assert sessions(db, employee) == []
    db.refresh(employee)
    assert employee.presence_status == "UNKNOWN"


def test_match_without_enrolled_profile_requires_review(client, api_key, camera, db):
    emp = make_employee(db, "NOENROL", enrolled=False)
    r = send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 9), emp, confidence=0.99)
    assert r["review_status"] == "PENDING_REVIEW"
    assert sessions(db, emp) == []


def test_rejections_and_validation(client, api_key, camera, admin, employee):
    bad_cam = event_payload(camera, "PERSON_DETECTED", local_dt(*D, 9))
    bad_cam["camera_id"] = str(uuid.uuid4())
    assert client.post("/api/v1/internal/events", headers=api_key, json=bad_cam).json()["status"] == "rejected"

    naive = event_payload(camera, "PERSON_DETECTED", local_dt(*D, 9))
    naive["timestamp"] = "2026-12-10T09:00:00"
    assert client.post("/api/v1/internal/events", headers=api_key, json=naive).status_code == 422

    bad_conf = event_payload(camera, "PERSON_DETECTED", local_dt(*D, 9), confidence=1.5)
    assert client.post("/api/v1/internal/events", headers=api_key, json=bad_conf).status_code == 422

    traversal = event_payload(camera, "PERSON_DETECTED", local_dt(*D, 9), evidence_ref="../../etc/passwd")
    assert client.post("/api/v1/internal/events", headers=api_key, json=traversal).status_code == 422

    unknown_with_emp = event_payload(camera, "UNKNOWN_PERSON", local_dt(*D, 9), employee)
    assert client.post("/api/v1/internal/events", headers=api_key, json=unknown_with_emp).status_code == 422

    client.post(f"/api/v1/cameras/{camera.id}/disable", headers=admin)
    r = client.post("/api/v1/internal/events", headers=api_key,
                    json=event_payload(camera, "PERSON_DETECTED", local_dt(*D, 9)))
    assert r.json() == {**r.json(), "status": "rejected", "error": "camera is disabled"}


def test_batch_ingestion_sorted_and_isolated(client, api_key, camera, employee, db):
    events = [
        event_payload(camera, "ENTRY_DETECTED", local_dt(*D, 10, 30), employee),
        event_payload(camera, "EXIT_DETECTED", local_dt(*D, 10, 0), employee),
        {**event_payload(camera, "PERSON_DETECTED", local_dt(*D, 10)), "camera_id": str(uuid.uuid4())},
    ]
    r = client.post("/api/v1/internal/events/batch", headers=api_key, json={"events": events}).json()
    assert (r["created"], r["rejected"]) == (2, 1)
    [s] = sessions(db, employee)
    assert s.status == "CLOSED" and s.duration_seconds == 1800


def test_unknown_person_alert_deduplicated_per_track(client, api_key, camera, admin):
    for _ in range(3):
        send(client, api_key, camera, "UNKNOWN_PERSON", local_dt(*D, 9), confidence=0.9, tracking_id="t-7")
    send(client, api_key, camera, "UNKNOWN_PERSON", local_dt(*D, 9), confidence=0.2, tracking_id="t-8")
    alerts = client.get("/api/v1/alerts", headers=admin, params={"alert_type": "UNKNOWN_PERSON"}).json()
    assert alerts["total"] == 1
    assert alerts["items"][0]["details"]["requires_human_review"] is True


def test_camera_disconnected_event(client, api_key, camera, admin):
    send(client, api_key, camera, "CAMERA_DISCONNECTED", local_dt(*D, 9), metadata={"message": "stream lost"})
    cam = client.get(f"/api/v1/cameras/{camera.id}", headers=admin).json()
    assert cam["connection_status"] == "OFFLINE"
    assert client.get("/api/v1/alerts", headers=admin, params={"alert_type": "CAMERA_DISCONNECTED"}).json()["total"] == 1


# ---------------------------------------------------------------- entry / exit state machine


def test_exit_entry_creates_closed_outside_session(client, api_key, camera, employee, db, admin):
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 9), employee)   # arrival
    db.refresh(employee)
    assert employee.presence_status == "INSIDE"
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 13), employee)
    db.refresh(employee)
    assert employee.presence_status == "OUTSIDE"
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 13, 45), employee)
    [s] = sessions(db, employee)
    assert (s.status, s.duration_seconds, s.flags) == ("CLOSED", 45 * 60, [])
    db.refresh(employee)
    assert employee.presence_status == "INSIDE"


def test_duplicate_events_within_window_are_ignored(client, api_key, camera, employee, db):
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 13), employee)
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 13, 0) .replace(second=10), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 13, 30), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 13, 30).replace(second=20), employee)
    [s] = sessions(db, employee)
    assert s.status == "CLOSED" and s.duration_seconds == 1800


def test_missing_entry_and_missing_exit_are_flagged(client, api_key, camera, employee, db):
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 11), employee)
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 14), employee)    # entry was missed
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 14, 20), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 16), employee)   # exit was missed
    s = sessions(db, employee)
    assert [(x.status, x.flags) for x in s] == [
        ("INCOMPLETE", ["MISSING_ENTRY"]),
        ("CLOSED", []),
        ("INCOMPLETE", ["MISSING_EXIT"]),
    ]
    assert s[2].started_at is None and s[2].ended_at is not None


def test_end_of_day_departure_is_overnight(client, api_key, camera, employee, db):
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 18), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(2026, 12, 11, 9), employee)
    [s] = sessions(db, employee)
    assert s.status == "OVERNIGHT"


def test_out_of_order_event_triggers_replay(client, api_key, camera, employee, db):
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 12), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 15), employee)
    # A delayed event (from a buffered camera) arrives late
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 12, 30), employee)
    s = sessions(db, employee)
    closed = [x for x in s if x.status == "CLOSED"]
    assert len(closed) == 1 and closed[0].duration_seconds == 30 * 60
    assert any("MISSING_EXIT" in x.flags for x in s)   # 12:30 entry → 15:00 entry without exit


def test_zone_sessions_and_implicit_close(client, api_key, camera, employee, zones, db):
    send(client, api_key, camera, "ZONE_ENTERED", local_dt(*D, 9), employee, zone_id=zones["work"].id)
    send(client, api_key, camera, "ZONE_ENTERED", local_dt(*D, 11), employee, zone_id=zones["break"].id)
    send(client, api_key, camera, "ZONE_EXITED", local_dt(*D, 11, 15), employee, zone_id=zones["break"].id)
    send(client, api_key, camera, "ZONE_EXITED", local_dt(*D, 12), employee, zone_id=zones["work"].id)
    s = sessions(db, employee, SessionType.ZONE)
    assert [(x.zone_id, x.status, x.duration_seconds) for x in s] == [
        (zones["work"].id, "CLOSED", 2 * 3600),
        (zones["break"].id, "CLOSED", 15 * 60),
        (zones["work"].id, "INCOMPLETE", None),
    ]
    assert "IMPLICIT_CLOSE" in s[0].flags and "MISSING_ZONE_ENTRY" in s[2].flags


def test_exit_closes_zone_sessions_and_restricted_zone_alert(client, api_key, camera, employee, zones, db, admin):
    send(client, api_key, camera, "ZONE_ENTERED", local_dt(*D, 9), employee, zone_id=zones["server"].id)
    alerts = client.get("/api/v1/alerts", headers=admin, params={"alert_type": "UNEXPECTED_MOVEMENT"}).json()
    assert alerts["total"] == 1 and "Possible" in alerts["items"][0]["title"]
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 10), employee)
    [z] = sessions(db, employee, SessionType.ZONE)
    assert z.status == "CLOSED" and "CLOSED_BY_EXIT" in z.flags


def test_frequent_exit_indicator(client, api_key, camera, employee, admin):
    client.patch("/api/v1/settings", headers=admin, json={"values": {"frequent_exit_count": 3}})
    for h in (10, 12, 14):
        send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, h), employee)
        send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, h, 10), employee)
    alerts = client.get("/api/v1/alerts", headers=admin, params={"alert_type": "FREQUENT_EXIT"}).json()
    assert alerts["total"] == 1
    assert alerts["items"][0]["details"]["exit_count"] == 3


# ---------------------------------------------------------------- review & corrections


def test_review_verifies_uncertain_event_and_rebuilds_sessions(client, api_key, camera, employee, db, supervisor):
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 12), employee)
    pending = send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 12, 40), employee, identity_confidence=0.6)
    assert pending["review_status"] == "PENDING_REVIEW"
    assert sessions(db, employee)[0].status == "OPEN"

    queue = client.get("/api/v1/events/review-queue", headers=supervisor).json()
    assert queue["total"] == 1
    r = client.post(f"/api/v1/events/{pending['id']}/review", headers=supervisor,
                    json={"decision": "VERIFIED", "note": "Confirmed via evidence"})
    assert r.status_code == 200, r.text
    assert r.json()["review_status"] == "VERIFIED" and r.json()["employee_id"] == str(employee.id)
    [s] = sessions(db, employee)
    assert s.status == "CLOSED" and s.duration_seconds == 40 * 60

    # Rejecting it again re-opens the outside session
    r = client.post(f"/api/v1/events/{pending['id']}/review", headers=supervisor,
                    json={"decision": "REJECTED", "note": "Wrong person after all"})
    assert r.status_code == 200
    [s] = sessions(db, employee)
    assert s.status == "OPEN"
    history = client.get(f"/api/v1/events/{pending['id']}/corrections", headers=supervisor).json()
    assert [h["action"] for h in history] == ["REVIEW_VERIFIED", "REVIEW_REJECTED"]


def test_review_can_reassign_to_other_employee(client, api_key, camera, employee, db, supervisor):
    other = make_employee(db, "E-200")
    ev = send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 12), employee, identity_confidence=0.5)
    r = client.post(f"/api/v1/events/{ev['id']}/review", headers=supervisor,
                    json={"decision": "VERIFIED", "employee_id": str(other.id), "note": "It was E-200"})
    assert r.json()["employee_id"] == str(other.id)
    assert r.json()["reported_employee_id"] == str(employee.id)   # original AI suggestion kept
    assert sessions(db, employee) == [] and len(sessions(db, other)) == 1


def test_manual_correction_keeps_ai_event_immutable(client, api_key, camera, employee, db, admin, supervisor):
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 9), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 14), employee)   # exit missed
    [s] = sessions(db, employee)
    assert "MISSING_EXIT" in s.flags
    before_event = db.get(DetectionEvent, s.end_event_id)
    original = (before_event.occurred_at, before_event.event_type, before_event.confidence)

    # supervisors cannot correct, admins can
    body = {"started_at": local_dt(*D, 13).isoformat(), "reason": "Guard log confirms exit at 13:00"}
    assert client.post(f"/api/v1/movements/sessions/{s.id}/correct", headers=supervisor, json=body).status_code == 403
    r = client.post(f"/api/v1/movements/sessions/{s.id}/correct", headers=admin, json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert (out["status"], out["duration_seconds"], out["is_corrected"], out["flags"]) == ("CLOSED", 3600, True, [])

    db.expire_all()
    ev = db.get(DetectionEvent, s.end_event_id)
    assert (ev.occurred_at, ev.event_type, ev.confidence) == original
    hist = client.get(f"/api/v1/movements/sessions/{s.id}/corrections", headers=admin).json()
    assert hist[0]["before"]["started_at"] is None and hist[0]["after"]["started_at"] is not None

    # A later replay (new late event) does not wipe the human correction
    send(client, api_key, camera, "FACE_RECOGNIZED", local_dt(*D, 10), employee)
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 8), employee)
    db.expire_all()
    assert db.get(MovementSession, s.id).is_corrected is True


def test_manual_session_and_overlap_protection(client, admin, employee, db):
    body = {"employee_id": str(employee.id), "started_at": local_dt(*D, 10).isoformat(),
            "ended_at": local_dt(*D, 11).isoformat(), "reason": "Camera offline; guard log"}
    r = client.post("/api/v1/movements/sessions", headers=admin, json=body)
    assert r.status_code == 201 and r.json()["source"] == "MANUAL"
    overlap = {**body, "started_at": local_dt(*D, 10, 30).isoformat(), "ended_at": local_dt(*D, 12).isoformat()}
    assert client.post("/api/v1/movements/sessions", headers=admin, json=overlap).status_code == 409
    void = client.post(f"/api/v1/movements/sessions/{r.json()['id']}/correct", headers=admin,
                       json={"void": True, "reason": "entered in error"})
    assert void.json()["status"] == "VOID"


def test_presence_endpoint_and_timeline(client, api_key, camera, employee, admin, zones):
    send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 9), employee)
    send(client, api_key, camera, "ZONE_ENTERED", local_dt(*D, 9, 5), employee, zone_id=zones["work"].id)
    send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 12), employee)
    p = client.get("/api/v1/movements/presence", headers=admin).json()
    [me] = [x for x in p if x["employee"]["id"] == str(employee.id)]
    assert me["presence_status"] == "OUTSIDE" and me["outside_since"] is not None
    tl = client.get(f"/api/v1/employees/{employee.id}/timeline", headers=admin,
                    params={"start_date": "2026-12-10", "end_date": "2026-12-10"}).json()
    kinds = [i["kind"] for i in tl]
    assert kinds.count("EVENT") == 3 and kinds.count("SESSION") == 2
    times = [i["at"] for i in tl]
    assert times == sorted(times)


def test_inactive_employee_events_are_not_attributed(client, api_key, camera, employee, admin, db):
    client.post(f"/api/v1/employees/{employee.id}/deactivate", headers=admin)
    r = send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 9), employee)
    assert r["review_status"] == "PENDING_REVIEW"
    assert db.get(Employee, employee.id).presence_status == "UNKNOWN"


def test_employee_sees_only_own_movements(client, api_key, camera, employee, db):
    from app.models.enums import RoleName
    from tests.conftest import auth_headers, make_user

    other = make_employee(db, "E-200", full_name="Other Employee")
    for emp in (employee, other):
        send(client, api_key, camera, "EXIT_DETECTED", local_dt(*D, 13), emp)
        send(client, api_key, camera, "ENTRY_DETECTED", local_dt(*D, 13, 30), emp)
    make_user(db, "self@test.io", RoleName.EMPLOYEE, employee_id=employee.id)
    h = auth_headers(client, "self@test.io")
    r = client.get("/api/v1/auth/me/movements", headers=h, params={"start_date": "2026-12-10", "end_date": "2026-12-10"})
    assert r.status_code == 200
    [row] = r.json()
    assert row["session_type"] == "OUTSIDE" and row["duration_seconds"] == 1800
    assert "employee_id" not in row and "start_event_id" not in row  # no AI/camera internals
    # employees still cannot read the admin movement endpoints
    assert client.get("/api/v1/movements/sessions", headers=h).status_code == 403
    bad = client.get("/api/v1/auth/me/movements", headers=h, params={"start_date": "2026-12-10", "end_date": "2026-10-01"})
    assert bad.status_code == 422
