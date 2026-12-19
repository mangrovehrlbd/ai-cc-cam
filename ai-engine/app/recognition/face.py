"""Face detection (YuNet), alignment and embedding (SFace) using OpenCV's DNN models.

Both models are small ONNX files that run on CPU. The recogniser produces 128-d
embeddings compared with cosine similarity (same person ≈ 0.5–0.95, different ≈ < 0.3).
"""

import threading
from dataclasses import dataclass

import cv2
import numpy as np

MODEL_NAME = "sface"
MODEL_VERSION = "2021dec"


@dataclass
class FaceObservation:
    box: tuple[int, int, int, int]  # x, y, w, h in frame pixels
    score: float
    sharpness: float
    row: np.ndarray  # YuNet row (box + 5 landmarks + score), frame coordinates
    embedding: np.ndarray | None = None

    @property
    def size(self) -> int:
        return min(self.box[2], self.box[3])


class FaceAnalyzer:
    def __init__(self, detector_path: str, recognizer_path: str, *, score_threshold: float = 0.85,
                 min_size: int = 40, min_sharpness: float = 40.0):
        self._detector = cv2.FaceDetectorYN.create(detector_path, "", (320, 320), score_threshold, 0.3, 50)
        self._recognizer = cv2.FaceRecognizerSF.create(recognizer_path, "")
        self.score_threshold = score_threshold
        self.min_size = min_size
        self.min_sharpness = min_sharpness
        self._lock = threading.Lock()  # OpenCV DNN nets are not thread-safe

    # ------------------------------------------------------------------ detection
    def detect_faces(self, image: np.ndarray) -> list[FaceObservation]:
        h, w = image.shape[:2]
        if h < 10 or w < 10:
            return []
        with self._lock:
            self._detector.setInputSize((w, h))
            _, faces = self._detector.detect(image)
        if faces is None:
            return []
        out = []
        for row in faces:
            x, y, fw, fh = (int(round(v)) for v in row[:4])
            x0, y0 = max(x, 0), max(y, 0)
            crop = image[y0:y0 + max(fh, 1), x0:x0 + max(fw, 1)]
            out.append(FaceObservation(box=(x, y, fw, fh), score=float(row[14]), sharpness=_sharpness(crop),
                                       row=row.copy()))
        return out

    def quality_issue(self, face: FaceObservation) -> str | None:
        if face.score < self.score_threshold:
            return "low detection score"
        if face.size < self.min_size:
            return "face too small"
        if face.sharpness < self.min_sharpness:
            return "image too blurry"
        return None

    def embed(self, image: np.ndarray, face: FaceObservation) -> np.ndarray:
        with self._lock:
            aligned = self._recognizer.alignCrop(image, face.row)
            feature = self._recognizer.feature(aligned)
        vec = feature.flatten().astype(np.float32)
        return vec / (np.linalg.norm(vec) + 1e-9)

    def analyze_person(self, frame: np.ndarray, person_box: np.ndarray) -> FaceObservation | None:
        """Find the best-quality face in the upper part of a person box and embed it."""
        fh, fw = frame.shape[:2]
        x1, y1, x2, y2 = (float(v) for v in person_box)
        bw, bh = x2 - x1, y2 - y1
        if bw < self.min_size or bh < self.min_size:
            return None
        rx1, rx2 = int(max(0, x1 - 0.15 * bw)), int(min(fw, x2 + 0.15 * bw))
        ry1, ry2 = int(max(0, y1 - 0.10 * bh)), int(min(fh, y1 + 0.60 * bh))
        region = frame[ry1:ry2, rx1:rx2]
        faces = [f for f in self.detect_faces(region) if self.quality_issue(f) is None]
        if not faces:
            return None
        best = max(faces, key=lambda f: (f.size, f.score))
        best.row[[0, 4, 6, 8, 10, 12]] += rx1  # map x coords back to the frame
        best.row[[1, 5, 7, 9, 11, 13]] += ry1  # map y coords back to the frame
        x, y, w, h = best.box
        best.box = (x + rx1, y + ry1, w, h)
        best.embedding = self.embed(frame, best)
        return best


def _sharpness(crop: np.ndarray) -> float:
    if crop.size == 0:
        return 0.0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) + 1e-9))
