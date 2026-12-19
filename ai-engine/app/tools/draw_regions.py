"""Draw zone polygons and crossing lines on a camera frame; prints normalised JSON for the backend.

  python -m app.tools.draw_regions --device 0
  python -m app.tools.draw_regions --image snapshot.jpg

Mouse: left-click adds a point. Keys:
  z  finish the current points as a zone polygon (>= 3 points)
  l  finish the current 2 points as a crossing line (you are asked which side is ENTRY)
  u  undo last point · r reset everything · q finish and print JSON

Paste the result into PATCH /api/v1/cameras/{id} as "zone_regions" / "crossing_lines" and replace
the zone_id placeholders with real zone UUIDs (GET /api/v1/zones).
"""

import argparse
import json
import sys

import cv2

from app.core.geometry import side_of_line


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--device", type=int, default=0)
    ap.add_argument("--image")
    args = ap.parse_args(argv)
    if args.image:
        frame = cv2.imread(args.image)
    else:
        cap = cv2.VideoCapture(args.device, cv2.CAP_DSHOW) if sys.platform == "win32" else cv2.VideoCapture(args.device)
        for _ in range(10):  # let exposure settle
            ok, frame = cap.read()
        cap.release()
        frame = frame if ok else None
    if frame is None:
        print("could not read a frame")
        return 1
    h, w = frame.shape[:2]
    points: list[tuple[float, float]] = []
    zones, lines = [], []

    def on_mouse(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN:
            points.append((round(x / w, 4), round(y / h, 4)))

    win = "draw regions"
    cv2.namedWindow(win)
    cv2.setMouseCallback(win, on_mouse)
    while True:
        view = frame.copy()
        px = lambda p: (int(p[0] * w), int(p[1] * h))  # noqa: E731
        for z in zones:
            pts = [px(p) for p in z["polygon"]]
            for a, b in zip(pts, pts[1:] + pts[:1]):
                cv2.line(view, a, b, (200, 120, 40), 2)
        for ln in lines:
            cv2.line(view, px(ln["start"]), px(ln["end"]), (0, 220, 255), 2)
        for p in points:
            cv2.circle(view, px(p), 4, (0, 255, 0), -1)
        cv2.putText(view, "click points | z zone | l line | u undo | r reset | q done", (8, 20),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.imshow(win, view)
        key = cv2.waitKey(30) & 0xFF
        if key == ord("q"):
            break
        if key == ord("u") and points:
            points.pop()
        elif key == ord("r"):
            points.clear(), zones.clear(), lines.clear()
        elif key == ord("z") and len(points) >= 3:
            zones.append({"zone_id": f"REPLACE-WITH-ZONE-UUID-{len(zones) + 1}", "polygon": list(points)})
            points.clear()
        elif key == ord("l") and len(points) == 2:
            start, end = points
            print("Click a point on the ENTRY (inside) side of the line, then press any key.")
            points.clear()
            while not points:
                cv2.waitKey(50)
            side = side_of_line(start, end, points[-1]) or "right"
            lines.append({"line_id": f"line-{len(lines) + 1}", "name": f"Line {len(lines) + 1}",
                          "start": list(start), "end": list(end), "entry_side": side})
            points.clear()
    cv2.destroyAllWindows()
    print(json.dumps({"zone_regions": zones, "crossing_lines": lines}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
