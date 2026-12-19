"""Face enrolment from authorised sample images.

Workflow: an administrator records consent in the backend (creating a PENDING profile);
the engine then enrols the employee from sample images (webcam capture or uploaded files),
stores the encrypted template locally and reports the outcome to the backend. Sample images
are processed in memory only and never written to disk.
"""

import uuid
from dataclasses import dataclass, field

import numpy as np

from app.recognition.face import MODEL_NAME, MODEL_VERSION, FaceAnalyzer
from app.recognition.identity import Gallery
from app.recognition.store import BiometricStore

MIN_SAMPLE_CONSISTENCY = 0.50


@dataclass
class EnrollmentOutcome:
    success: bool
    profile_id: uuid.UUID
    employee_id: uuid.UUID
    reference: str | None = None
    quality_score: float | None = None
    sample_count: int = 0
    failure_reason: str | None = None
    rejected_samples: list[str] = field(default_factory=list)

    def backend_payload(self) -> dict:
        return {
            "success": self.success,
            "reference": self.reference,
            "model_name": MODEL_NAME,
            "model_version": MODEL_VERSION,
            "quality_score": self.quality_score,
            "sample_count": self.sample_count,
            "failure_reason": self.failure_reason,
        }


def extract_sample(analyzer: FaceAnalyzer, image: np.ndarray) -> tuple[np.ndarray | None, float, str | None]:
    """Return (embedding, detection score, rejection reason). Requires exactly one good face."""
    faces = analyzer.detect_faces(image)
    if not faces:
        return None, 0.0, "no face found"
    good = [f for f in faces if analyzer.quality_issue(f) is None]
    if len(faces) > 1 and len(good) != 1:
        return None, 0.0, "more than one face in the image"
    if not good:
        return None, 0.0, analyzer.quality_issue(faces[0])
    if len(good) > 1:
        return None, 0.0, "more than one face in the image"
    face = good[0]
    return analyzer.embed(image, face), face.score, None


def enroll(
    analyzer: FaceAnalyzer,
    store: BiometricStore,
    gallery: Gallery,
    *,
    profile_id: uuid.UUID,
    employee_id: uuid.UUID,
    images: list[np.ndarray],
    min_samples: int = 3,
    duplicate_threshold: float = 0.42,
) -> EnrollmentOutcome:
    outcome = EnrollmentOutcome(success=False, profile_id=profile_id, employee_id=employee_id)
    embeddings, scores = [], []
    for i, img in enumerate(images):
        emb, score, reason = extract_sample(analyzer, img)
        if emb is None:
            outcome.rejected_samples.append(f"sample {i + 1}: {reason}")
            continue
        embeddings.append(emb)
        scores.append(score)
    outcome.sample_count = len(embeddings)
    if len(embeddings) < min_samples:
        outcome.failure_reason = f"only {len(embeddings)} usable samples (need {min_samples})"
        return outcome

    mat = np.vstack(embeddings)
    sims = mat @ mat.T
    n = len(embeddings)
    consistency = float((sims.sum() - n) / (n * (n - 1)))
    if consistency < MIN_SAMPLE_CONSISTENCY:
        outcome.failure_reason = "samples do not appear to show the same person"
        return outcome

    mean = mat.mean(axis=0)
    mean /= np.linalg.norm(mean) + 1e-9
    clash = gallery.match(mean, exclude=employee_id)
    if clash is not None and clash.similarity >= duplicate_threshold:
        outcome.failure_reason = "face closely matches another enrolled employee; manual check required"
        return outcome

    outcome.reference = store.save(profile_id, employee_id, mat, f"{MODEL_NAME}-{MODEL_VERSION}")
    outcome.quality_score = round(float(np.clip(np.mean(scores) * min(1.0, consistency / 0.7), 0, 1)), 3)
    outcome.success = True
    return outcome
