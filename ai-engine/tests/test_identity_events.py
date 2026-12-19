import uuid

import numpy as np

from app.event_processing.events import EmitterConfig, EventEmitter
from app.recognition.identity import Gallery, IdentityResolver, IdentityThresholds, MatchResult, map_similarity
from app.schemas.models import EventType
from tests.conftest import ZONE_ID, camera, make_track, move

A, B = uuid.uuid4(), uuid.uuid4()
TH = IdentityThresholds(accept=0.42, suggest=0.30, margin=0.05, min_votes=2, unknown_min_faces=3)


def unit(v):
    v = np.asarray(v, np.float32)
    return v / np.linalg.norm(v)


def test_similarity_mapping_never_auto_accepts_weak_matches():
    assert map_similarity(0.42, 0.42, 0.30) == 0.80
    assert 0.80 <= map_similarity(0.7, 0.42, 0.30) <= 1.0
    assert 0.50 <= map_similarity(0.35, 0.42, 0.30) < 0.80
    assert map_similarity(0.1, 0.42, 0.30) < 0.5


def test_gallery_match_reports_second_best():
    g = Gallery()
    g.replace({A: unit([1, 0, 0])[None], B: unit([0, 1, 0])[None]})
    m = g.match(unit([0.9, 0.1, 0]))
    assert m.employee_id == A and m.similarity > m.second_best
    assert g.match(unit([1, 0, 0]), exclude=A).employee_id == B


def test_identity_confirmed_only_after_consistent_votes():
    r = IdentityResolver(TH)
    r.observe(MatchResult(A, 0.6, 0.1))
    d = r.decision()
    assert d.status == "CANDIDATE" and d.review_hint == "PENDING_REVIEW" and d.identity_confidence <= 0.79
    r.observe(MatchResult(A, 0.62, 0.1))
    d = r.decision()
    assert d.status == "CONFIRMED" and d.employee_id == A and d.identity_confidence >= 0.80 and d.review_hint is None


def test_identity_conflict_is_never_auto_resolved():
    r = IdentityResolver(TH)
    for _ in range(3):
        r.observe(MatchResult(A, 0.6, 0.1))
    r.observe(MatchResult(B, 0.6, 0.1))
    d = r.decision()
    assert d.status == "CONFLICT" and d.review_hint == "PENDING_REVIEW" and d.identity_confidence <= 0.79


def test_small_margin_and_weak_similarity_only_suggest():
    r = IdentityResolver(TH)
    r.observe(MatchResult(A, 0.50, 0.48))   # ambiguous between two employees
    r.observe(MatchResult(A, 0.50, 0.48))
    assert r.decision().status == "CANDIDATE"
    r2 = IdentityResolver(TH)
    for _ in range(3):
        r2.observe(MatchResult(A, 0.1, -1))
    assert r2.decision().status == "UNKNOWN" and r2.decision().employee_id is None


class Sink:
    def __init__(self):
        self.events = []

    def __call__(self, event, evidence):
        self.events.append((event, evidence))


def emitter(clock, **cfg):
    sink = Sink()
    return EventEmitter(camera(), sink, EmitterConfig(**cfg), clock=lambda: clock[0]), sink


def test_movement_event_waits_for_identity_then_carries_it():
    clock = [0.0]
    em, sink = emitter(clock, identity_wait_seconds=3)
    t = make_track()
    move(t, 100.0, 0.3)
    r = t.data["identity"] = IdentityResolver(TH)
    em.queue_movement(EventType.ENTRY_DETECTED, t, 100.0, zone_id=ZONE_ID, subject="line:door", metadata={})
    assert em.flush() == 0 and em.pending_count == 1
    r.observe(MatchResult(A, 0.6, 0.1))
    r.observe(MatchResult(A, 0.6, 0.1))
    assert em.flush() == 1
    ev = sink.events[0][0]
    assert ev.employee_id == A and ev.identity_confidence >= 0.8 and ev.review_status is None
    assert ev.timestamp.timestamp() == 100.0  # original crossing time kept
    body = ev.to_backend()
    assert body["event_type"] == "ENTRY_DETECTED" and body["employee_id"] == str(A)
    assert "review_status" not in body and body["metadata"]["identity_status"] == "CONFIRMED"


def test_unidentified_event_released_after_wait_without_employee():
    clock = [0.0]
    em, sink = emitter(clock, identity_wait_seconds=3)
    t = make_track()
    move(t, 5.0, 0.3)
    em.queue_movement(EventType.ZONE_ENTERED, t, 5.0, zone_id=ZONE_ID, subject="zone", metadata={})
    clock[0] = 3.1
    assert em.flush() == 1
    ev = sink.events[0][0]
    assert ev.employee_id is None and ev.identity_confidence is None


def test_candidate_and_low_certainty_are_sent_for_review():
    clock = [0.0]
    em, sink = emitter(clock)
    t = make_track()
    move(t, 1.0, 0.3)
    t.data["identity"] = r = IdentityResolver(TH)
    r.observe(MatchResult(A, 0.9, 0.1))  # one strong vote is still only a candidate
    em.queue_movement(EventType.EXIT_DETECTED, t, 1.0, zone_id=None, subject="line:door", metadata={},
                      force_review=True)
    em.flush(force=True)
    ev = sink.events[0][0]
    assert ev.review_status == "PENDING_REVIEW" and ev.identity_confidence <= 0.79 and ev.employee_id == A


def test_duplicate_events_are_suppressed():
    clock = [0.0]
    em, sink = emitter(clock, dedupe_seconds=10)
    t = make_track()
    move(t, 1.0, 0.3)
    for ts in (1.0, 4.0, 12.0):
        em.queue_movement(EventType.ENTRY_DETECTED, t, ts, zone_id=None, subject="line:door", metadata={})
    em.flush(force=True)
    assert len(sink.events) == 2 and em.suppressed == 1
    ids = {e.event_id for e, _ in sink.events}
    assert len(ids) == 2  # every event has its own unique id


def test_evidence_only_for_unknown_or_review_events():
    clock = [0.0]
    em, sink = emitter(clock, evidence_enabled=True)
    frame = np.zeros((480, 640, 3), np.uint8)
    t = make_track()
    move(t, 1.0, 0.3)
    jpeg = em.snapshot(frame, t.box)
    assert jpeg[:2] == b"\xff\xd8"
    em.emit_simple(EventType.UNKNOWN_PERSON, t, 1.0, 0.9, evidence=jpeg)
    em.emit_simple(EventType.PERSON_DETECTED, t, 1.0, 0.9, evidence=jpeg)
    assert sink.events[0][1] == jpeg and sink.events[1][1] is None
