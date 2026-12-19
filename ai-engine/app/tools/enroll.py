"""Enrol a consented employee face profile.

Consent must first be recorded in the backend (POST /api/v1/employees/{id}/face-profiles), which
creates a PENDING profile. This tool then builds the encrypted template from sample images and
reports the result to the backend. Images are processed in memory only and never saved.

  python -m app.tools.enroll --list
  python -m app.tools.enroll --profile-id <uuid> --images path/to/folder
  python -m app.tools.enroll --profile-id <uuid> --webcam 0 --samples 5
"""

import argparse
import sys
import uuid
from pathlib import Path

import cv2

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.pipeline.manager import EngineManager

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".bmp"}


def capture_from_webcam(device: int, samples: int, face) -> list:
    cap = cv2.VideoCapture(device, cv2.CAP_DSHOW) if sys.platform == "win32" else cv2.VideoCapture(device)
    images = []
    print(f"Look at the camera. SPACE captures a sample ({samples} needed), q aborts. Vary the angle slightly.")
    try:
        while len(images) < samples:
            ok, frame = cap.read()
            if not ok:
                raise SystemExit("webcam could not be read")
            view = frame.copy()
            faces = face.detect_faces(frame)
            for f in faces:
                x, y, w, h = f.box
                issue = face.quality_issue(f)
                cv2.rectangle(view, (x, y), (x + w, y + h), (0, 200, 0) if issue is None else (0, 0, 255), 2)
                if issue:
                    cv2.putText(view, issue, (x, y - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 1)
            cv2.putText(view, f"samples {len(images)}/{samples}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                        (255, 255, 255), 2)
            cv2.imshow("enrolment (not recorded)", view)
            key = cv2.waitKey(1) & 0xFF
            if key == ord("q"):
                raise SystemExit("aborted")
            if key == 32:
                if len(faces) == 1 and face.quality_issue(faces[0]) is None:
                    images.append(frame)
                else:
                    print("  sample rejected: need exactly one clear face")
    finally:
        cap.release()
        cv2.destroyAllWindows()
    return images


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list profiles waiting for enrolment")
    ap.add_argument("--profile-id")
    ap.add_argument("--employee-id", help="only needed offline (no backend)")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--images", help="folder with sample photos (one face each)")
    src.add_argument("--webcam", type=int, help="capture samples from this webcam index")
    ap.add_argument("--samples", type=int, default=5)
    args = ap.parse_args(argv)

    settings = get_settings()
    configure_logging("WARNING")
    mgr = EngineManager(settings, start_delivery=False, detector=object())
    mgr._init_face()
    if mgr.enrollment_sync is None:
        print("Face recognition unavailable: set DATA_ENCRYPTION_KEY and make sure the models exist.")
        return 2
    print(mgr.sync_enrollments())
    if args.list:
        for p in mgr.pending_enrollments():
            print(f"  profile {p['profile_id']}  employee {p['employee_code']} ({p['employee_id']})")
        return 0
    if not args.profile_id or not (args.images or args.webcam is not None):
        ap.error("--profile-id and --images/--webcam are required")
    if args.images:
        files = sorted(p for p in Path(args.images).iterdir() if p.suffix.lower() in IMAGE_EXT)
        images = [img for img in (cv2.imread(str(p)) for p in files) if img is not None]
    else:
        images = capture_from_webcam(args.webcam, args.samples, mgr.face)
    try:
        outcome = mgr.enroll(uuid.UUID(args.profile_id), images,
                             employee_id=uuid.UUID(args.employee_id) if args.employee_id else None,
                             report=mgr.client is not None)
    except (LookupError, RuntimeError) as exc:
        print(f"Enrolment failed: {exc}")
        return 1
    finally:
        images.clear()
    for r in outcome.rejected_samples:
        print(f"  {r}")
    if outcome.success:
        print(f"Enrolled: {outcome.sample_count} samples, quality {outcome.quality_score}")
    else:
        print(f"Not enrolled: {outcome.failure_reason}")
    return 0 if outcome.success else 1


if __name__ == "__main__":
    sys.exit(main())
