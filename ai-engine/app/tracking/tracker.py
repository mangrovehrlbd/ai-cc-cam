"""ByteTrack multi-object tracking (Ultralytics implementation) and per-track state.

A tracking ID is a *camera-local* label for one continuous track. It is NOT an employee
identity and is never linked across cameras.
"""

from collections import deque
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import numpy as np

from app.core.geometry import Point, foot_point


@dataclass
class TrackedBox:
    track_id: int
    xyxy: np.ndarray  # pixel coordinates
    confidence: float


class ByteTrackTracker:
    def __init__(
        self,
        *,
        frame_rate: float,
        high_thresh: float = 0.45,
        low_thresh: float = 0.1,
        new_track_thresh: float = 0.5,
        match_thresh: float = 0.8,
        buffer_seconds: float = 2.0,
    ):
        from ultralytics.trackers.byte_tracker import BYTETracker

        args = SimpleNamespace(
            tracker_type="bytetrack",
            track_high_thresh=high_thresh,
            track_low_thresh=low_thresh,
            new_track_thresh=new_track_thresh,
            track_buffer=max(1, int(round(buffer_seconds * frame_rate))),
            match_thresh=match_thresh,
            fuse_score=True,
        )
        self._tracker = BYTETracker(args)

    def update(self, persons: np.ndarray, frame_shape: tuple[int, int]) -> list[TrackedBox]:
        from ultralytics.engine.results import Boxes

        data = persons if len(persons) else np.zeros((0, 6), dtype=np.float32)
        out = self._tracker.update(Boxes(data, frame_shape).numpy())
        return [TrackedBox(track_id=int(row[4]), xyxy=row[:4].astype(np.float32), confidence=float(row[5]))
                for row in out]


@dataclass
class TrackState:
    key: str  # camera-scoped tracking id sent to the backend, e.g. "a1b2c3d4-17"
    track_id: int
    first_seen: float
    last_seen: float
    hits: int = 0
    box: np.ndarray | None = None
    confidence: float = 0.0
    frame_size: tuple[int, int] = (640, 480)  # (width, height)
    # (timestamp, foot point, normalised box height)
    history: deque = field(default_factory=lambda: deque(maxlen=120))
    data: dict[str, Any] = field(default_factory=dict)  # per-analyser scratch space

    @property
    def foot(self) -> Point:
        return self.history[-1][1]

    @property
    def body_height(self) -> float:
        return max(self.history[-1][2], 1e-3)


class TrackRegistry:
    """Keeps state for live tracks and reports new and expired ones."""

    def __init__(self, camera_key: str, *, expire_seconds: float = 3.0, min_hits: int = 3):
        self.camera_key = camera_key
        self.expire_seconds = expire_seconds
        self.min_hits = min_hits
        self.tracks: dict[int, TrackState] = {}

    def update(self, boxes: list[TrackedBox], ts: float, width: int, height: int
               ) -> tuple[list[TrackState], list[TrackState], list[TrackState]]:
        """Returns (active confirmed tracks seen this frame, newly confirmed tracks, expired tracks)."""
        active, confirmed_now = [], []
        for b in boxes:
            st = self.tracks.get(b.track_id)
            if st is None:
                st = TrackState(key=f"{self.camera_key}-{b.track_id}", track_id=b.track_id,
                                first_seen=ts, last_seen=ts)
                self.tracks[b.track_id] = st
            st.last_seen = ts
            st.hits += 1
            st.box = b.xyxy
            st.confidence = b.confidence
            st.frame_size = (width, height)
            st.history.append((ts, foot_point(b.xyxy, width, height), float((b.xyxy[3] - b.xyxy[1]) / height)))
            if st.hits == self.min_hits:
                confirmed_now.append(st)
            if st.hits >= self.min_hits:
                active.append(st)
        expired = [st for st in self.tracks.values() if ts - st.last_seen > self.expire_seconds]
        for st in expired:
            del self.tracks[st.track_id]
        return active, confirmed_now, [st for st in expired if st.hits >= self.min_hits]

    def flush(self) -> list[TrackState]:
        """Expire every confirmed track (pipeline shutdown)."""
        out = [st for st in self.tracks.values() if st.hits >= self.min_hits]
        self.tracks.clear()
        return out
