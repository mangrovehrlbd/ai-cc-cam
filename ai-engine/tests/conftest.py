import uuid
from pathlib import Path

import numpy as np
import pytest
from cryptography.fernet import Fernet

from app.core.config import Settings
from app.core.geometry import foot_point
from app.detection.detector import DetectionResult
from app.schemas.models import CameraConfig, CrossingLine, ZoneRegion
from app.tracking.tracker import TrackState

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
CAM_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
ZONE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")


def make_settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        _env_file=None, DATA_DIR=tmp_path / "data", MODELS_DIR=MODELS, BACKEND_API_KEY="", CONTROL_API_KEY="",
        DATA_ENCRYPTION_KEY=Fernet.generate_key().decode(), TARGET_FPS=10, EVIDENCE_ENABLED=False,
        LOCAL_CONFIG_PATH=tmp_path / "cams.yaml",
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings(tmp_path):
    return make_settings(tmp_path)


def camera(**kw) -> CameraConfig:
    data = dict(id=CAM_ID, name="test-cam", camera_type="WEBCAM", source_identifier="0")
    data.update(kw)
    return CameraConfig(**data)


def door_line(entry_side="right") -> CrossingLine:
    # vertical line at x=0.5 drawn top->bottom: "right" side is the LEFT half of the image
    return CrossingLine(line_id="door", name="Door", start=(0.5, 0.0), end=(0.5, 1.0), entry_side=entry_side)


def left_zone() -> ZoneRegion:
    return ZoneRegion(zone_id=ZONE_ID, zone_name="Left", polygon=[(0, 0), (0.5, 0), (0.5, 1), (0, 1)])


def make_track(track_id: int = 1, hits: int = 10) -> TrackState:
    st = TrackState(key=f"cam-{track_id}", track_id=track_id, first_seen=0.0, last_seen=0.0, hits=hits)
    return st


def move(track: TrackState, ts: float, x: float, y: float = 0.8, w: int = 640, h: int = 480) -> None:
    """Place the track's foot point at normalised (x, y)."""
    box = np.array([x * w - 30, y * h - 200, x * w + 30, y * h], dtype=np.float32)
    track.box, track.last_seen, track.confidence = box, ts, 0.9
    track.hits += 1
    track.history.append((ts, foot_point(box, w, h), 200 / h))


class ScriptedDetector:
    """Returns a person box moving along a scripted path (one box per frame)."""

    name = "scripted"

    def __init__(self, positions: list[tuple[float, float] | None], w: int = 640, h: int = 480):
        self.positions = positions
        self.i = 0
        self.w, self.h = w, h

    def detect(self, frame):
        pos = self.positions[min(self.i, len(self.positions) - 1)]
        self.i += 1
        if pos is None:
            return DetectionResult(persons=np.zeros((0, 6), np.float32), inference_ms=1.0)
        x, y = pos
        box = [x * self.w - 40, y * self.h - 220, x * self.w + 40, y * self.h, 0.9, 0]
        return DetectionResult(persons=np.array([box], np.float32), inference_ms=1.0)
