"""Experimental activity indicators. Each analyser is independently configurable and replaceable.

These are *indicators for review*, not classifications:
* MovementAnalyzer  — notable displacement, and RAPID_MOVEMENT (e.g. running) as an unusual
  movement indicator. Speeds are measured in body heights per second so they do not depend
  on the camera distance.
* PhoneActivityAnalyzer — a phone-shaped object detected near the head region for several
  seconds. Holding a phone, touching the face or carrying another object can trigger it, so
  it is OFF by default and always marked experimental.

Prolonged absence from a zone is computed by the backend from zone sessions (it needs data
across cameras and time), so it is intentionally not duplicated here.
"""

from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from app.tracking.tracker import TrackState


@dataclass
class ActivitySignal:
    track: TrackState
    kind: str  # "MOVEMENT" | "RAPID_MOVEMENT" | "POSSIBLE_PHONE_ACTIVITY"
    at: float
    confidence: float
    metadata: dict = field(default_factory=dict)


class ActivityAnalyzer(Protocol):
    name: str

    def update(self, track: TrackState, ts: float, context: dict) -> list[ActivitySignal]: ...


class MovementAnalyzer:
    name = "movement"

    def __init__(self, *, movement_enabled: bool, min_displacement: float, interval_seconds: float,
                 rapid_enabled: bool, rapid_speed: float, rapid_min_seconds: float):
        self.movement_enabled = movement_enabled
        self.min_displacement = min_displacement
        self.interval_seconds = interval_seconds
        self.rapid_enabled = rapid_enabled
        self.rapid_speed = rapid_speed
        self.rapid_min_seconds = rapid_min_seconds

    def _speed(self, track: TrackState, window: float = 0.6) -> float | None:
        h = track.history
        if len(h) < 3:
            return None
        t_now, p_now, height = h[-1]
        for t_old, p_old, _ in reversed(h):
            if t_now - t_old >= window:
                dist = float(np.hypot(p_now[0] - p_old[0], p_now[1] - p_old[1]))
                return dist / max(height, 1e-3) / (t_now - t_old)
        return None

    def update(self, track: TrackState, ts: float, context: dict) -> list[ActivitySignal]:
        out: list[ActivitySignal] = []
        st = track.data.setdefault("movement", {"anchor": (ts, track.foot), "last_emit": 0.0,
                                                "rapid_since": None, "rapid_emitted": False})
        if self.movement_enabled:
            anchor_t, anchor_p = st["anchor"]
            disp = float(np.hypot(track.foot[0] - anchor_p[0], track.foot[1] - anchor_p[1])) / track.body_height
            if disp >= self.min_displacement and ts - st["last_emit"] >= self.interval_seconds:
                out.append(ActivitySignal(track, "MOVEMENT", ts, min(0.99, track.confidence),
                                          {"indicator": "MOVEMENT", "displacement_body_heights": round(disp, 2)}))
                st["last_emit"], st["anchor"] = ts, (ts, track.foot)
        if self.rapid_enabled:
            speed = self._speed(track)
            if speed is not None and speed >= self.rapid_speed:
                if st["rapid_since"] is None:
                    st["rapid_since"] = ts
                elif ts - st["rapid_since"] >= self.rapid_min_seconds and not st["rapid_emitted"]:
                    st["rapid_emitted"] = True
                    out.append(ActivitySignal(track, "RAPID_MOVEMENT", st["rapid_since"], 0.6,
                                              {"indicator": "RAPID_MOVEMENT", "experimental": True,
                                               "speed_body_heights_per_s": round(speed, 2)}))
            else:
                st["rapid_since"] = None
                st["rapid_emitted"] = False
        return out


class PhoneActivityAnalyzer:
    name = "phone"

    def __init__(self, *, enabled: bool, min_seconds: float, gap_tolerance: float = 1.0):
        self.enabled = enabled
        self.min_seconds = min_seconds
        self.gap_tolerance = gap_tolerance

    @staticmethod
    def phone_near_head(person_box: np.ndarray, phones: np.ndarray) -> float | None:
        """Highest phone confidence whose centre lies in the head/upper-torso band of the person."""
        x1, y1, x2, y2 = person_box
        w, h = x2 - x1, y2 - y1
        hx1, hx2 = x1 - 0.15 * w, x2 + 0.15 * w
        hy1, hy2 = y1 - 0.05 * h, y1 + 0.35 * h
        best = None
        for px1, py1, px2, py2, conf, _ in phones:
            cx, cy = (px1 + px2) / 2, (py1 + py2) / 2
            if hx1 <= cx <= hx2 and hy1 <= cy <= hy2:
                best = max(best or 0.0, float(conf))
        return best

    def update(self, track: TrackState, ts: float, context: dict) -> list[ActivitySignal]:
        if not self.enabled or track.box is None:
            return []
        phones = context.get("phones")
        st = track.data.setdefault("phone", {"since": None, "last_hit": None, "confs": [], "emitted": False})
        conf = self.phone_near_head(track.box, phones) if phones is not None and len(phones) else None
        if conf is not None:
            if st["since"] is None or (st["last_hit"] and ts - st["last_hit"] > self.gap_tolerance):
                st.update(since=ts, confs=[], emitted=False)
            st["last_hit"] = ts
            st["confs"].append(conf)
            if not st["emitted"] and ts - st["since"] >= self.min_seconds:
                st["emitted"] = True
                # Penalised confidence: object detection alone cannot confirm a call.
                score = round(float(np.mean(st["confs"])) * 0.8, 3)
                return [ActivitySignal(track, "POSSIBLE_PHONE_ACTIVITY", st["since"], score, {
                    "experimental": True, "method": "phone_object_near_head",
                    "duration_seconds": round(ts - st["since"], 1),
                    "caveat": "May be a held phone, a hand near the face or another object.",
                })]
        elif st["last_hit"] and ts - st["last_hit"] > self.gap_tolerance:
            st.update(since=None, confs=[], emitted=False)
        return []
