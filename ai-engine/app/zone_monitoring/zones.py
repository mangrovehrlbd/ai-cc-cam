"""Polygon zone monitoring with debounce.

A track *enters* a zone once its foot point has stayed inside for ZONE_ENTER_SECONDS and
*exits* once it has stayed outside for ZONE_EXIT_SECONDS. Event timestamps are the moment
the transition actually started (not the moment it was confirmed). A track that disappears
while inside a zone produces a ZONE_EXITED with reason "track_lost".
"""

import uuid
from dataclasses import dataclass, field

from app.core.geometry import point_in_polygon
from app.schemas.models import ZoneRegion
from app.tracking.tracker import TrackState


@dataclass
class ZoneTransition:
    track: TrackState
    zone_id: uuid.UUID
    kind: str  # "ENTER" | "EXIT"
    at: float
    dwell_seconds: float | None = None
    metadata: dict = field(default_factory=dict)


@dataclass
class _ZoneTrackState:
    inside: bool = False
    candidate_since: float | None = None
    outside_since: float | None = None
    entered_at: float | None = None


class ZoneMonitor:
    def __init__(self, regions: list[ZoneRegion], *, enter_seconds: float = 1.0, exit_seconds: float = 1.5):
        self.regions = regions
        self.enter_seconds = enter_seconds
        self.exit_seconds = exit_seconds

    def _states(self, track: TrackState) -> dict[uuid.UUID, _ZoneTrackState]:
        return track.data.setdefault("zones", {})

    def zones_containing(self, point) -> list[ZoneRegion]:
        return [r for r in self.regions if point_in_polygon(point, r.polygon)]

    def update(self, track: TrackState, ts: float) -> list[ZoneTransition]:
        out: list[ZoneTransition] = []
        states = self._states(track)
        point = track.foot
        for region in self.regions:
            st = states.setdefault(region.zone_id, _ZoneTrackState())
            inside_now = point_in_polygon(point, region.polygon)
            if not st.inside:
                if inside_now:
                    if st.candidate_since is None:
                        st.candidate_since = ts
                    if ts - st.candidate_since >= self.enter_seconds:
                        st.inside, st.entered_at, st.outside_since = True, st.candidate_since, None
                        out.append(ZoneTransition(track, region.zone_id, "ENTER", st.candidate_since,
                                                  metadata={"zone_name": region.zone_name}))
                else:
                    st.candidate_since = None
            else:
                if not inside_now:
                    if st.outside_since is None:
                        st.outside_since = ts
                    if ts - st.outside_since >= self.exit_seconds:
                        dwell = st.outside_since - (st.entered_at if st.entered_at is not None else st.outside_since)
                        out.append(ZoneTransition(track, region.zone_id, "EXIT", st.outside_since,
                                                  dwell_seconds=round(dwell, 1),
                                                  metadata={"zone_name": region.zone_name}))
                        states[region.zone_id] = _ZoneTrackState()
                else:
                    st.outside_since = None
        return out

    def track_lost(self, track: TrackState) -> list[ZoneTransition]:
        out = []
        for zone_id, st in self._states(track).items():
            if st.inside:
                at = st.outside_since if st.outside_since is not None else track.last_seen
                out.append(ZoneTransition(track, zone_id, "EXIT", at,
                                          dwell_seconds=round(at - (st.entered_at if st.entered_at is not None else at), 1),
                                          metadata={"reason": "track_lost"}))
        self._states(track).clear()
        return out

    def current_zones(self, track: TrackState) -> list[uuid.UUID]:
        return [zid for zid, st in self._states(track).items() if st.inside]
