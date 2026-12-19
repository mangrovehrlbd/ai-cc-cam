"""Virtual line crossing (entry / exit) with direction certainty.

A crossing is detected when the track's foot point moves across the line *segment*. It is
held for LINE_CONFIRM_SECONDS; crossing back inside that window cancels it as jitter. The
crossing is reported with certainty HIGH only when the person moved clearly beyond the line
(LINE_MIN_TRAVEL) on a track with enough history — otherwise LOW, which the engine sends
to the backend as PENDING_REVIEW. A per-track/per-line cooldown suppresses duplicates.
"""

from dataclasses import dataclass, field

from app.core.geometry import distance_to_line, segments_intersect, side_of_line
from app.schemas.models import CrossingLine
from app.tracking.tracker import TrackState

MIN_HITS_FOR_HIGH = 5


@dataclass
class LineCrossing:
    track: TrackState
    line: CrossingLine
    direction: str  # "ENTRY" | "EXIT"
    at: float
    certainty: str  # "HIGH" | "LOW"
    metadata: dict = field(default_factory=dict)


@dataclass
class _Pending:
    direction: str
    at: float
    from_side: str
    max_distance: float
    hits_at_crossing: int


@dataclass
class _LineTrackState:
    last_side: str | None = None
    pending: _Pending | None = None
    last_emitted: dict = field(default_factory=dict)  # direction -> timestamp
    cancelled: int = 0


class LineCrossingDetector:
    def __init__(self, lines: list[CrossingLine], *, confirm_seconds: float = 0.8,
                 min_travel: float = 0.04, cooldown_seconds: float = 5.0):
        self.lines = lines
        self.confirm_seconds = confirm_seconds
        self.min_travel = min_travel
        self.cooldown_seconds = cooldown_seconds

    def _state(self, track: TrackState, line: CrossingLine) -> _LineTrackState:
        return track.data.setdefault("lines", {}).setdefault(line.line_id, _LineTrackState())

    def _finalize(self, track: TrackState, line: CrossingLine, st: _LineTrackState, reason: str
                  ) -> LineCrossing | None:
        p = st.pending
        st.pending = None
        if p is None:
            return None
        last = st.last_emitted.get(p.direction)
        if last is not None and p.at - last < self.cooldown_seconds:
            return None
        st.last_emitted[p.direction] = p.at
        high = p.max_distance >= self.min_travel and p.hits_at_crossing >= MIN_HITS_FOR_HIGH
        return LineCrossing(
            track=track, line=line, direction=p.direction, at=p.at, certainty="HIGH" if high else "LOW",
            metadata={"line_id": line.line_id, "line_name": line.name, "travel_beyond_line": round(p.max_distance, 3),
                      "confirmed_by": reason, "jitter_cancellations": st.cancelled},
        )

    def update(self, track: TrackState, ts: float) -> list[LineCrossing]:
        out: list[LineCrossing] = []
        cur = track.foot
        prev = track.history[-2][1] if len(track.history) >= 2 else None
        for line in self.lines:
            st = self._state(track, line)
            side_now = side_of_line(line.start, line.end, cur)
            if st.pending is not None:
                if side_now == st.pending.from_side:
                    st.pending = None  # crossed back quickly: jitter
                    st.cancelled += 1
                else:
                    st.pending.max_distance = max(st.pending.max_distance, distance_to_line(line.start, line.end, cur))
                    if ts - st.pending.at >= self.confirm_seconds:
                        crossing = self._finalize(track, line, st, "confirm_window")
                        if crossing:
                            out.append(crossing)
            elif (prev is not None and st.last_side is not None and side_now is not None
                  and side_now != st.last_side and segments_intersect(prev, cur, line.start, line.end)):
                st.pending = _Pending(
                    direction="ENTRY" if side_now == line.entry_side else "EXIT",
                    at=ts, from_side=st.last_side,
                    max_distance=distance_to_line(line.start, line.end, cur),
                    hits_at_crossing=track.hits,
                )
            if side_now is not None:
                st.last_side = side_now
        return out

    def track_lost(self, track: TrackState) -> list[LineCrossing]:
        """A person who crossed and then left the view still counts (typical at a gate)."""
        out = []
        for line in self.lines:
            st = self._state(track, line)
            if st.pending is not None:
                crossing = self._finalize(track, line, st, "track_lost")
                if crossing:
                    out.append(crossing)
        return out
