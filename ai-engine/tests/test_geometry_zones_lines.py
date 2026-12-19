from app.core.geometry import point_in_polygon, segments_intersect, side_of_line
from app.zone_monitoring.lines import LineCrossingDetector
from app.zone_monitoring.zones import ZoneMonitor
from tests.conftest import ZONE_ID, door_line, left_zone, make_track, move


def test_point_in_polygon_and_sides():
    square = [(0, 0), (1, 0), (1, 1), (0, 1)]
    assert point_in_polygon((0.5, 0.5), square)
    assert not point_in_polygon((1.5, 0.5), square)
    # downward vertical line: screen-right is "left" (y axis points down)
    assert side_of_line((0.5, 0), (0.5, 1), (0.8, 0.5)) == "left"
    assert side_of_line((0.5, 0), (0.5, 1), (0.2, 0.5)) == "right"
    assert side_of_line((0.5, 0), (0.5, 1), (0.5, 0.5)) is None
    assert segments_intersect((0.4, 0.5), (0.6, 0.5), (0.5, 0), (0.5, 1))
    assert not segments_intersect((0.4, 0.5), (0.45, 0.5), (0.5, 0), (0.5, 1))


def test_zone_enter_requires_dwell_and_reports_start_time():
    zm = ZoneMonitor([left_zone()], enter_seconds=1.0, exit_seconds=1.5)
    t = make_track()
    move(t, 0.0, 0.8)
    assert zm.update(t, 0.0) == []
    move(t, 1.0, 0.3)
    assert zm.update(t, 1.0) == []          # just arrived
    move(t, 1.5, 0.3)
    assert zm.update(t, 1.5) == []
    move(t, 2.1, 0.3)
    [enter] = zm.update(t, 2.1)
    assert enter.kind == "ENTER" and enter.zone_id == ZONE_ID and enter.at == 1.0
    assert zm.current_zones(t) == [ZONE_ID]


def test_zone_brief_flicker_is_ignored_and_exit_has_dwell():
    zm = ZoneMonitor([left_zone()], enter_seconds=0.5, exit_seconds=1.5)
    t = make_track()
    for ts in (0.0, 0.6):
        move(t, ts, 0.3)
        zm.update(t, ts)
    assert zm.current_zones(t) == [ZONE_ID]
    move(t, 1.0, 0.7)                          # out for 0.5 s only (detection jitter)
    assert zm.update(t, 1.0) == []
    move(t, 1.5, 0.3)
    assert zm.update(t, 1.5) == []
    move(t, 5.0, 0.7)
    zm.update(t, 5.0)
    move(t, 7.0, 0.7)
    [exit_] = zm.update(t, 7.0)
    assert exit_.kind == "EXIT" and exit_.at == 5.0 and exit_.dwell_seconds == 5.0


def test_zone_track_lost_closes_open_zone():
    zm = ZoneMonitor([left_zone()], enter_seconds=0.0)
    t = make_track()
    move(t, 0.0, 0.3)
    zm.update(t, 0.0)
    [exit_] = zm.track_lost(t)
    assert exit_.kind == "EXIT" and exit_.metadata["reason"] == "track_lost"


def _walk(detector, track, xs, t0=0.0, dt=0.2):
    out = []
    for i, x in enumerate(xs):
        ts = t0 + i * dt
        move(track, ts, x)
        out += detector.update(track, ts)
    return out


def test_line_crossing_entry_high_certainty():
    det = LineCrossingDetector([door_line("right")], confirm_seconds=0.6, min_travel=0.04)
    t = make_track(hits=10)
    out = _walk(det, t, [0.8, 0.7, 0.6, 0.45, 0.4, 0.35, 0.3, 0.3])  # right half -> left half
    [c] = out
    assert c.direction == "ENTRY" and c.certainty == "HIGH"
    assert c.metadata["line_id"] == "door"


def test_line_crossing_exit_direction():
    det = LineCrossingDetector([door_line("right")], confirm_seconds=0.6)
    t = make_track(hits=10)
    [c] = _walk(det, t, [0.2, 0.3, 0.4, 0.55, 0.6, 0.65, 0.7, 0.7])
    assert c.direction == "EXIT"


def test_line_jitter_is_cancelled():
    det = LineCrossingDetector([door_line()], confirm_seconds=0.8)
    t = make_track(hits=10)
    out = _walk(det, t, [0.52, 0.49, 0.51, 0.48, 0.52, 0.53, 0.53, 0.53, 0.53])
    assert out == []
    assert t.data["lines"]["door"].cancelled >= 1


def test_line_low_certainty_for_short_or_shallow_crossing():
    det = LineCrossingDetector([door_line()], confirm_seconds=0.4, min_travel=0.04)
    t = make_track(hits=1)  # brand-new track
    [c] = _walk(det, t, [0.52, 0.49, 0.49, 0.49, 0.49])
    assert c.certainty == "LOW"


def test_line_crossing_confirmed_when_track_lost_and_cooldown():
    det = LineCrossingDetector([door_line()], confirm_seconds=5.0, cooldown_seconds=5.0)
    t = make_track(hits=10)
    assert _walk(det, t, [0.7, 0.6, 0.4]) == []
    [c] = det.track_lost(t)
    assert c.direction == "ENTRY" and c.metadata["confirmed_by"] == "track_lost"
    # second identical crossing inside the cooldown window is suppressed
    _walk(det, t, [0.7, 0.6, 0.4], t0=1.0)
    assert det.track_lost(t) == []
