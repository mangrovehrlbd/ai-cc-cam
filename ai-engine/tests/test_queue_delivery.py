import json
import uuid

import httpx

from app.backend_client.client import BackendClient
from app.backend_client.delivery import DeliveryWorker
from app.event_processing.queue import EventQueue


def payload(event_type="ENTRY_DETECTED", **kw):
    p = {"event_id": f"evt-{uuid.uuid4().hex}", "camera_id": str(uuid.uuid4()), "event_type": event_type,
         "timestamp": "2026-12-15T08:00:00+00:00", "confidence": 0.9, "metadata": {}}
    p.update(kw)
    return p


class FakeBackend:
    """httpx MockTransport handler emulating the backend's internal API."""

    def __init__(self):
        self.down = False
        self.auth_ok = True
        self.received: dict[str, dict] = {}
        self.bad_ids: set[str] = set()
        self.evidence = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("connection refused")
        if not self.auth_ok:
            return httpx.Response(401, json={"error": {"code": "unauthorized"}})
        path = request.url.path
        if path.endswith("/evidence"):
            self.evidence += 1
            return httpx.Response(200, json={"evidence_ref": f"cam/2026-12-15/{self.evidence}.jpg"})
        if path.endswith("/events/batch"):
            events = json.loads(request.content)["events"]
            if any(e["event_id"] in self.bad_ids for e in events):
                return httpx.Response(422, json={"error": {"code": "validation_error"}})
            return httpx.Response(200, json={"results": [self._store(e) for e in events]})
        if path.endswith("/events"):
            e = json.loads(request.content)
            if e["event_id"] in self.bad_ids:
                return httpx.Response(422, json={"error": {"code": "validation_error"}})
            return httpx.Response(200, json=self._store(e))
        return httpx.Response(404)

    def _store(self, e):
        status = "duplicate" if e["event_id"] in self.received else "created"
        self.received[e["event_id"]] = e
        return {"event_id": e["event_id"], "status": status}


def worker(tmp_path, backend):
    q = EventQueue(tmp_path / "q.db")
    client = BackendClient("http://backend", "key", transport=httpx.MockTransport(backend))
    return q, DeliveryWorker(q, client, max_backoff=60)


def test_queue_survives_restart(tmp_path):
    q = EventQueue(tmp_path / "q.db")
    p = payload()
    q.put(p)
    q.put(p)  # same event_id twice -> stored once
    q.close()
    q2 = EventQueue(tmp_path / "q.db")
    assert [i.event_id for i in q2.due(10)] == [p["event_id"]]


def test_queue_limit_drops_low_priority_first(tmp_path):
    q = EventQueue(tmp_path / "q.db", max_events=3)
    keep = [payload("ENTRY_DETECTED") for _ in range(3)]
    q.put(payload("PERSON_DETECTED"))
    for p in keep:
        q.put(p)
    assert {i.event_id for i in q.due(10)} == {p["event_id"] for p in keep}


def test_delivery_success(tmp_path):
    backend = FakeBackend()
    q, w = worker(tmp_path, backend)
    for _ in range(3):
        q.put(payload())
    assert w.process_once() == 3
    assert len(backend.received) == 3 and q.stats()["pending"] == 0 and w.online is True


def test_network_outage_keeps_events_and_retries(tmp_path):
    backend = FakeBackend()
    q, w = worker(tmp_path, backend)
    p = payload()
    q.put(p)
    backend.down = True
    assert w.process_once() == 0
    assert w.online is False and q.stats()["pending"] == 1
    assert q.due(10) == []  # backed off
    backend.down = False
    assert len(q.due(10, now=1e12)) == 1
    # simulate time passing: make it due again
    q._conn.execute("UPDATE events SET next_attempt_at=0")
    assert w.process_once() == 1
    assert p["event_id"] in backend.received and q.stats()["pending"] == 0


def test_resend_after_ambiguous_failure_is_idempotent(tmp_path):
    backend = FakeBackend()
    q, w = worker(tmp_path, backend)
    p = payload()
    backend.received[p["event_id"]] = p  # backend stored it, but the engine never saw the response
    q.put(p)
    assert w.process_once() == 1
    assert len(backend.received) == 1 and q.stats()["pending"] == 0


def test_invalid_event_is_isolated_and_dead_lettered(tmp_path):
    backend = FakeBackend()
    q, w = worker(tmp_path, backend)
    good, bad = payload(), payload()
    backend.bad_ids.add(bad["event_id"])
    q.put(good)
    q.put(bad)
    w.process_once()
    assert good["event_id"] in backend.received
    stats = q.stats()
    assert stats["pending"] == 0 and stats["dead"] == 1
    assert q.dead_letters()[0]["event_id"] == bad["event_id"]


def test_auth_failure_keeps_events(tmp_path):
    backend = FakeBackend()
    backend.auth_ok = False
    q, w = worker(tmp_path, backend)
    q.put(payload())
    assert w.process_once() == 0
    assert q.stats()["pending"] == 1 and "credentials" in w.last_error


def test_evidence_uploaded_before_event(tmp_path):
    backend = FakeBackend()
    q, w = worker(tmp_path, backend)
    p = payload("UNKNOWN_PERSON")
    q.put(p, evidence=b"\xff\xd8fakejpeg")
    w.process_once()
    sent = backend.received[p["event_id"]]
    assert sent["evidence_reference"].endswith(".jpg") and backend.evidence == 1
