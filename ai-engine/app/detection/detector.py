"""Person (and optional phone) detection with Ultralytics YOLO.

The same model instance can be shared by several camera pipelines; inference is
serialised with a lock, which is the efficient choice on a CPU. On an NVIDIA GPU set
INFERENCE_DEVICE=cuda:0 (and optionally USE_HALF_PRECISION=true).
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

logger = logging.getLogger(__name__)

PERSON_CLASS = 0
PHONE_CLASS = 67  # COCO "cell phone"


@dataclass
class DetectionResult:
    persons: np.ndarray  # (N, 6): x1, y1, x2, y2, confidence, class
    phones: np.ndarray = field(default_factory=lambda: np.zeros((0, 6), dtype=np.float32))
    inference_ms: float = 0.0


class Detector(Protocol):
    name: str

    def detect(self, frame: np.ndarray) -> DetectionResult: ...


def resolve_device(requested: str) -> str:
    if requested != "auto":
        return requested
    try:
        import torch

        return "cuda:0" if torch.cuda.is_available() else "cpu"
    except Exception:
        return "cpu"


class YoloDetector:
    def __init__(
        self,
        model_path: str,
        *,
        device: str = "cpu",
        imgsz: int = 640,
        person_confidence: float = 0.45,
        phone_confidence: float = 0.35,
        detect_phones: bool = False,
        half: bool = False,
    ):
        from ultralytics import YOLO

        self.device = resolve_device(device)
        self.model = YOLO(model_path)
        self.name = f"yolo:{model_path.replace(chr(92), '/').split('/')[-1]}"
        self.imgsz = imgsz
        self.person_confidence = person_confidence
        self.phone_confidence = phone_confidence
        self.detect_phones = detect_phones
        self.half = half and self.device.startswith("cuda")
        self._lock = threading.Lock()
        self._classes = [PERSON_CLASS, PHONE_CLASS] if detect_phones else [PERSON_CLASS]
        logger.info("Loaded %s on %s", self.name, self.device)

    def warmup(self) -> None:
        self.detect(np.zeros((480, 640, 3), dtype=np.uint8))

    def detect(self, frame: np.ndarray) -> DetectionResult:
        min_conf = min(self.person_confidence, self.phone_confidence) if self.detect_phones else self.person_confidence
        with self._lock:
            start = time.perf_counter()
            extra = {"half": True} if self.half else {}
            result = self.model.predict(
                frame, imgsz=self.imgsz, conf=min_conf, classes=self._classes, device=self.device,
                verbose=False, **extra,
            )[0]
            elapsed = (time.perf_counter() - start) * 1000
        boxes = result.boxes
        if boxes is None or len(boxes) == 0:
            return DetectionResult(persons=np.zeros((0, 6), dtype=np.float32), inference_ms=elapsed)
        data = np.concatenate(
            [boxes.xyxy.cpu().numpy(), boxes.conf.cpu().numpy()[:, None], boxes.cls.cpu().numpy()[:, None]], axis=1
        ).astype(np.float32)
        persons = data[(data[:, 5] == PERSON_CLASS) & (data[:, 4] >= self.person_confidence)]
        phones = data[(data[:, 5] == PHONE_CLASS) & (data[:, 4] >= self.phone_confidence)]
        return DetectionResult(persons=persons, phones=phones, inference_ms=elapsed)
