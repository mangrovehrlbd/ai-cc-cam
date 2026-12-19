"""End-to-end pipeline tests with a scripted detector (real ByteTrack, zones, lines, emitter)."""

import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from app.camera.capture import CaptureStats
from app.pipeline.processor import CameraProcessor
from app.schemas.models import EventType
from tests.conftest import ZONE_ID, ScriptedDetector, camera, door_line, left_zone, make_settings

BACKEND_PY = Path(__file__).resolve().parents[2] / "backend" / ".venv" / "Scripts" / "python.exe"
if os.name != "nt":
    BACKEND_PY = Path(__file__).resolve().parents[2] / "backend" / ".venv" / "bin" / "python"


def walk_path():
    # enter from the right, cross the door at x=0.5, stay in the left zone, then leave the view
    xs = list(np.linspace(0.85, 0.25, 31))
    return [(x, 0.85) for x in xs] + [(0.25, 0.85)] * 20 + [None] * 45


def run(proc, n, t0=1_000_000.0, dt=0.1):
    frame = np.zeros((480, 640, 3), np.uint8)
    for i in range(n):
        proc.process_frame(frame, t0 + i * dt)


@pytest.fixture
def pipeline(tmp_path):
    events = []
    s = make_settings(tmp_path, EMIT_PERSON_DETECTED=True, TRACK_MIN_HITS=3, TRACK_EXPIRE_SECONDS=3.0,
                      ZONE_ENTER_SECONDS=1.0, ZONE_EXIT_SECONDS=1.5, LINE_CONFIRM_SECONDS=0.5)
    cam = camera(zone_regions=[left_zone()], crossing_lines=[door_line("right")], processing_config={"fps": 10})
    path = walk_path()
    proc = CameraProcessor(cam, None, ScriptedDetector(path), s, lambda e, ev: events.append(e), annotate=True)
    return proc, events, len(path)


def test_person_walk_produces_entry_and_zone_events(pipeline):
    proc, events, n = pipeline
    run(proc, n)
    proc.finish()
    types = [e.event_type for e in events]
    assert types.count(EventType.PERSON_DETECTED) == 1
    assert types.count(EventType.ENTRY_DETECTED) == 1
    assert EventType.EXIT_DETECTED not in types
    assert types.count(EventType.ZONE_ENTERED) == 1 and types.count(EventType.ZONE_EXITED) == 1
    entry = next(e for e in events if e.event_type == EventType.ENTRY_DETECTED)
    assert entry.employee_id is None  # no face recognition -> never an identity
    assert entry.metadata["direction_certainty"] == "HIGH" and entry.review_status is None
    zone_exit = next(e for e in events if e.event_type == EventType.ZONE_EXITED)
    assert zone_exit.zone_id == ZONE_ID and zone_exit.metadata["reason"] == "track_lost"
    # every event belongs to the same camera-local track and has a unique id
    assert len({e.tracking_id for e in events}) == 1 and len({e.event_id for e in events}) == len(events)
    # event timestamps follow the frame timeline
    assert entry.timestamp.timestamp() < zone_exit.timestamp.timestamp()
    assert proc.latest_annotated() is not None and proc.stats["frames_processed"] == n


def test_reverse_walk_is_an_exit(tmp_path):
    events = []
    s = make_settings(tmp_path, EMIT_PERSON_DETECTED=False, LINE_CONFIRM_SECONDS=0.5)
    cam = camera(crossing_lines=[door_line("right")], processing_config={"fps": 10})
    path = [(x, 0.85) for x in np.linspace(0.2, 0.8, 31)] + [None] * 40
    proc = CameraProcessor(cam, None, ScriptedDetector(path), s, lambda e, ev: events.append(e))
    run(proc, len(path))
    proc.finish()
    assert [e.event_type for e in events] == [EventType.EXIT_DETECTED]


class DeadCapture:
    def __init__(self):
        self.stats = CaptureStats(connected=False, disconnected_since=time.time() - 60, last_error="read failures")

    def snapshot(self):
        return {"connected": False, "last_error": "read failures", "reconnects": 0, "resolution": None,
                "measured_fps": 0}


def test_camera_disconnect_event_sent_once(tmp_path):
    events = []
    s = make_settings(tmp_path, DISCONNECT_EVENT_AFTER_SECONDS=10)
    proc = CameraProcessor(camera(), DeadCapture(), ScriptedDetector([None]), s, lambda e, ev: events.append(e))
    proc._check_connection()
    proc._check_connection()
    assert [e.event_type for e in events] == [EventType.CAMERA_DISCONNECTED]
    assert proc.health()["status"] == "OFFLINE"


@pytest.mark.skipif(not BACKEND_PY.exists(), reason="backend virtualenv not found")
def test_payloads_match_backend_contract(pipeline, tmp_path):
    """Validate the engine's real payloads with the backend's own Pydantic schema."""
    proc, events, n = pipeline
    run(proc, n)
    proc.finish()
    proc.emitter.emit_simple(EventType.UNKNOWN_PERSON, None, time.time(), 0.7, {"faces_seen": 3},
                             review_hint="PENDING_REVIEW")
    payloads = [e.to_backend() for e in events]
    (tmp_path / "events.json").write_text(json.dumps({"events": payloads}))
    script = (
        "import json,sys; from app.schemas.event import DetectionEventBatchIn;"
        "b=DetectionEventBatchIn.model_validate(json.load(open(sys.argv[1])));"
        "print(len(b.events), sorted({e.review_status for e in b.events if e.review_status}))"
    )
    out = subprocess.run([str(BACKEND_PY), "-c", script, str(tmp_path / "events.json")],
                         cwd=BACKEND_PY.parents[2], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "JWT_SECRET_KEY": "x" * 40, "DATABASE_URL": "sqlite://"})
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.split()[0] == str(len(payloads))
    assert "PENDING_REVIEW" in out.stdout
