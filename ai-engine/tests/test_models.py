"""Tests that run the real models (skipped when the model files are missing)."""

import uuid
from pathlib import Path

import cv2
import numpy as np
import pytest
from cryptography.fernet import Fernet

from app.recognition.enrollment import enroll
from app.recognition.face import FaceAnalyzer
from app.recognition.identity import Gallery
from app.recognition.store import BiometricStore
from tests.conftest import MODELS

YUNET = MODELS / "face_detection_yunet_2023mar.onnx"
SFACE = MODELS / "face_recognition_sface_2021dec.onnx"
YOLO = MODELS / "yolo11n.pt"


def asset(name):
    ultralytics = pytest.importorskip("ultralytics")
    p = Path(ultralytics.__file__).parent / "assets" / name
    if not p.exists():
        pytest.skip(f"{name} not bundled")
    return cv2.imread(str(p))


@pytest.mark.skipif(not YOLO.exists(), reason="YOLO model missing")
def test_yolo_detects_people_and_tracker_keeps_ids():
    from app.detection.detector import YoloDetector
    from app.tracking.tracker import ByteTrackTracker

    det = YoloDetector(str(YOLO), device="cpu")
    img = asset("bus.jpg")
    r = det.detect(img)
    assert len(r.persons) >= 3 and (r.persons[:, 5] == 0).all()
    tracker = ByteTrackTracker(frame_rate=10)
    ids = None
    for shift in range(0, 30, 3):  # small camera pan: IDs must stay stable
        moved = r.persons.copy()
        moved[:, [0, 2]] += shift
        out = {b.track_id for b in tracker.update(moved, img.shape[:2])}
        if shift >= 6:
            ids = ids or out
            assert out == ids


@pytest.fixture(scope="module")
def faces():
    if not (YUNET.exists() and SFACE.exists()):
        pytest.skip("face models missing")
    return FaceAnalyzer(str(YUNET), str(SFACE), score_threshold=0.8, min_size=30, min_sharpness=5)


def face_crops(analyzer, img):
    """Crop each detected face with margin so every crop contains exactly one face."""
    out = []
    for f in analyzer.detect_faces(img):
        x, y, w, h = f.box
        m = int(0.6 * max(w, h))
        out.append(img[max(0, y - m):y + h + m, max(0, x - m):x + w + m].copy())
    return out


def augment(img):
    return [img, cv2.convertScaleAbs(img, alpha=1.15, beta=10), cv2.convertScaleAbs(img, alpha=0.9, beta=-10),
            cv2.GaussianBlur(img, (3, 3), 0)]


def test_enrollment_and_recognition(faces, tmp_path):
    img = asset("zidane.jpg")
    crops = face_crops(faces, img)
    assert len(crops) == 2
    a, b = crops
    store = BiometricStore(tmp_path / "bio", Fernet.generate_key().decode(), "eng")
    gallery = Gallery()
    emp_a, pid_a = uuid.uuid4(), uuid.uuid4()
    outcome = enroll(faces, store, gallery, profile_id=pid_a, employee_id=emp_a, images=augment(a))
    assert outcome.success, outcome.failure_reason
    assert outcome.reference == f"engine://eng/{pid_a}" and 0 < outcome.quality_score <= 1
    _, emb = store.load(pid_a)
    gallery.replace({emp_a: emb})

    flipped = cv2.flip(a, 1)  # unseen view of the same person
    obs = faces.detect_faces(flipped)[0]
    same = gallery.match(faces.embed(flipped, obs))
    assert same.employee_id == emp_a and same.similarity >= 0.42

    obs_b = faces.detect_faces(b)[0]
    other = gallery.match(faces.embed(b, obs_b))
    assert other.similarity < 0.30  # a different person is never a match


def test_enrollment_rejects_bad_samples(faces, tmp_path):
    img = asset("zidane.jpg")
    store = BiometricStore(tmp_path / "bio", Fernet.generate_key().decode(), "eng")
    blank = np.zeros((300, 300, 3), np.uint8)
    out = enroll(faces, store, Gallery(), profile_id=uuid.uuid4(), employee_id=uuid.uuid4(),
                 images=[img, blank, blank])  # two faces in one image, no face in others
    assert not out.success and out.sample_count == 0
    assert any("more than one face" in r for r in out.rejected_samples)
    a, b = face_crops(faces, img)
    mixed = enroll(faces, store, Gallery(), profile_id=uuid.uuid4(), employee_id=uuid.uuid4(),
                   images=[a, b, a, b])
    assert not mixed.success and "same person" in mixed.failure_reason
    assert store.profile_ids() == []


def test_duplicate_enrollment_of_another_employee_is_refused(faces, tmp_path):
    a, _ = face_crops(faces, asset("zidane.jpg"))
    store = BiometricStore(tmp_path / "bio", Fernet.generate_key().decode(), "eng")
    gallery = Gallery()
    first = uuid.uuid4()
    pid = uuid.uuid4()
    assert enroll(faces, store, gallery, profile_id=pid, employee_id=first, images=augment(a)).success
    gallery.replace({first: store.load(pid)[1]})
    dup = enroll(faces, store, gallery, profile_id=uuid.uuid4(), employee_id=uuid.uuid4(), images=augment(a))
    assert not dup.success and "another enrolled employee" in dup.failure_reason
