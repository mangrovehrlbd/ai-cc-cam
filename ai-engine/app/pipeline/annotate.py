"""Draw overlays for the webcam test window and preview stream."""

import cv2
import numpy as np

from app.core.geometry import to_pixels

COLORS = {
    "CONFIRMED": (60, 200, 60),
    "CANDIDATE": (0, 190, 255),
    "CONFLICT": (0, 140, 255),
    "UNKNOWN": (60, 60, 230),
    "NONE": (200, 200, 200),
}


def draw_overlay(frame: np.ndarray, processor, hud: dict | None = None) -> np.ndarray:
    img = frame.copy()
    h, w = img.shape[:2]
    cam = processor.camera

    # zones
    overlay = img.copy()
    for region in cam.zone_regions:
        pts = np.array(to_pixels(region.polygon, w, h), dtype=np.int32)
        color = (40, 40, 200) if region.is_restricted else (200, 120, 40)
        cv2.fillPoly(overlay, [pts], color)
        cv2.polylines(img, [pts], True, color, 2)
        label = region.zone_name or str(region.zone_id)[:8]
        cv2.putText(img, label, tuple(pts[0] + [4, 16]), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
    img = cv2.addWeighted(overlay, 0.18, img, 0.82, 0)

    # lines (arrow points to the entry side)
    for line in cam.crossing_lines:
        (x1, y1), (x2, y2) = to_pixels([line.start, line.end], w, h)
        cv2.line(img, (x1, y1), (x2, y2), (0, 220, 255), 2)
        mx, my = (x1 + x2) // 2, (y1 + y2) // 2
        dx, dy = x2 - x1, y2 - y1
        norm = max((dx * dx + dy * dy) ** 0.5, 1)
        nx, ny = (dy / norm, -dx / norm) if line.entry_side == "left" else (-dy / norm, dx / norm)
        cv2.arrowedLine(img, (mx, my), (int(mx + nx * 35), int(my + ny * 35)), (0, 220, 255), 2, tipLength=0.4)
        cv2.putText(img, f"{line.name or line.line_id} (ENTRY ->)", (x1 + 4, y1 - 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 220, 255), 1, cv2.LINE_AA)

    # tracks
    for st in processor.registry.tracks.values():
        if st.box is None or st.hits < processor.registry.min_hits or st.last_seen < processor.last_ts:
            continue
        resolver = st.data.get("identity")
        decision = resolver.decision() if resolver else None
        status = decision.status if decision else "NONE"
        color = COLORS.get(status, COLORS["NONE"])
        x1, y1, x2, y2 = (int(v) for v in st.box)
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        name = "?"
        if decision and decision.employee_id:
            name = processor.labels.get(decision.employee_id, str(decision.employee_id)[:8])
            if status != "CONFIRMED":
                name += " (review)"
        elif status == "UNKNOWN":
            name = "UNKNOWN"
        text = f"#{st.track_id} {name}"
        (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(img, (x1, max(0, y1 - th - 8)), (x1 + tw + 6, y1), color, -1)
        cv2.putText(img, text, (x1 + 3, y1 - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
        face = st.data.get("last_face_box")
        if face is not None:
            fx, fy, fw, fh = face
            cv2.rectangle(img, (fx, fy), (fx + fw, fy + fh), (255, 255, 255), 1)
        cv2.circle(img, (int((x1 + x2) / 2), y2), 4, color, -1)

    # HUD
    lines = [f"{cam.name}  proc {processor.stats['processed_fps']:.1f} fps  infer {processor.stats['inference_ms']:.0f} ms"]
    if hud:
        lines += [f"{k}: {v}" for k, v in hud.items()]
    for i, t in enumerate(lines):
        cv2.putText(img, t, (8, 20 + 18 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, t, (8, 20 + 18 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)

    # event log
    for i, ev in enumerate(reversed(processor.emitter.log[-6:])):
        who = processor.labels.get(ev.employee_id, str(ev.employee_id)[:8]) if ev.employee_id else (ev.tracking_id or "")
        flag = " [review]" if ev.review_status == "PENDING_REVIEW" else ""
        t = f"{ev.timestamp.astimezone().strftime('%H:%M:%S')} {ev.event_type.value} {who}{flag}"
        y = h - 12 - 18 * i
        cv2.putText(img, t, (8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(img, t, (8, y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (120, 255, 120), 1, cv2.LINE_AA)
    return img
