"""AI engine configuration (environment variables / .env)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    ENGINE_NAME: str = "ai-engine-1"
    ENGINE_VERSION: str = "1.0.0"
    LOG_LEVEL: str = "INFO"

    # --- Backend integration ---
    BACKEND_URL: str = "http://localhost:8000"
    BACKEND_API_KEY: str = ""                     # X-API-Key issued by the backend (service client)
    BACKEND_TIMEOUT_SECONDS: float = 10.0
    BACKEND_VERIFY_TLS: bool = True
    # backend = pull cameras/zones from the backend; file = use LOCAL_CONFIG_PATH (offline development)
    CONFIG_SOURCE: Literal["backend", "file"] = "backend"
    LOCAL_CONFIG_PATH: Path = BASE_DIR / "config" / "cameras.local.yaml"
    CONFIG_POLL_SECONDS: int = 30
    ENROLLMENT_POLL_SECONDS: int = 60
    HEALTH_REPORT_SECONDS: int = 15
    STATUS_REPORT_SECONDS: int = 30

    # --- Local storage ---
    DATA_DIR: Path = BASE_DIR / "data"
    MODELS_DIR: Path = BASE_DIR / "models"
    # Fernet key protecting face templates and the cached camera config (contains stream credentials).
    DATA_ENCRYPTION_KEY: str = ""

    # --- Control API (local health/control endpoints) ---
    CONTROL_HOST: str = "127.0.0.1"
    CONTROL_PORT: int = 8100
    CONTROL_API_KEY: str = ""                     # required for every control endpoint except /health

    # --- Capture ---
    FRAME_WIDTH: int = 640
    FRAME_HEIGHT: int = 480
    CAPTURE_FPS: int = 15
    TARGET_FPS: float = Field(8.0, gt=0, le=60)   # processing rate; frames above it are dropped
    RECONNECT_INITIAL_SECONDS: float = 1.0
    RECONNECT_MAX_SECONDS: float = 30.0
    DISCONNECT_EVENT_AFTER_SECONDS: float = 10.0
    PREVIEW_ENABLED: bool = True                  # keep an annotated frame for the control API preview

    # --- Detection ---
    YOLO_MODEL: str = "yolo11n.pt"                # nano model; .onnx / OpenVINO exports also work
    INFERENCE_DEVICE: str = "cpu"                 # "cpu", "cuda:0" (NVIDIA), "auto"
    INFERENCE_IMGSZ: int = 640
    PERSON_CONFIDENCE: float = Field(0.45, ge=0.05, le=0.99)
    PHONE_CONFIDENCE: float = Field(0.35, ge=0.05, le=0.99)
    USE_HALF_PRECISION: bool = False              # only effective on CUDA

    # --- Tracking (ByteTrack) ---
    TRACK_HIGH_THRESH: float = 0.45
    TRACK_LOW_THRESH: float = 0.1
    TRACK_NEW_THRESH: float = 0.5
    TRACK_MATCH_THRESH: float = 0.8
    TRACK_BUFFER_SECONDS: float = 2.0             # keep lost tracks this long (occlusion)
    TRACK_EXPIRE_SECONDS: float = 3.0             # forget a track after this long unseen
    TRACK_MIN_HITS: int = 3                       # frames before a track is considered real

    # --- Face recognition ---
    FACE_RECOGNITION_ENABLED: bool = True
    FACE_DETECTOR_MODEL: str = "face_detection_yunet_2023mar.onnx"
    FACE_RECOGNIZER_MODEL: str = "face_recognition_sface_2021dec.onnx"
    FACE_DETECTION_SCORE: float = 0.85
    FACE_MIN_SIZE_PX: int = 40
    FACE_MIN_SHARPNESS: float = 40.0              # variance of Laplacian
    FACE_INTERVAL_SECONDS: float = 0.5            # per-track face check interval until identified
    FACE_RECHECK_SECONDS: float = 5.0             # re-verification interval once identified
    # SFace cosine similarity thresholds
    FACE_ACCEPT_SIMILARITY: float = 0.42          # ≥ this (with margin) counts as a match vote
    FACE_SUGGEST_SIMILARITY: float = 0.30         # ≥ this is a candidate for human review only
    FACE_MIN_MARGIN: float = 0.05                 # best must beat 2nd-best employee by this
    FACE_MIN_VOTES: int = 2                       # consistent matches needed to confirm identity
    UNKNOWN_MIN_FACES: int = 3                    # good faces without a match → UNKNOWN_PERSON
    ENROLLMENT_MIN_SAMPLES: int = 3

    # --- Zones / lines ---
    ZONE_ENTER_SECONDS: float = 1.0               # must stay inside this long to count as entered
    ZONE_EXIT_SECONDS: float = 1.5                # must stay outside this long to count as exited
    LINE_CONFIRM_SECONDS: float = 0.8             # crossing confirmed if no re-crossing within this
    LINE_MIN_TRAVEL: float = 0.04                 # normalised distance beyond the line for HIGH certainty
    LINE_COOLDOWN_SECONDS: float = 5.0

    # --- Events ---
    IDENTITY_WAIT_SECONDS: float = 3.0            # hold movement events this long for identity
    EVENT_DEDUPE_SECONDS: float = 10.0
    EMIT_PERSON_DETECTED: bool = True
    EVIDENCE_ENABLED: bool = False                # upload snapshots for unknown/uncertain events
    EVIDENCE_JPEG_QUALITY: int = 80

    # --- Activity (experimental) ---
    MOVEMENT_EVENTS_ENABLED: bool = False
    MOVEMENT_MIN_DISPLACEMENT: float = 0.5        # body heights
    MOVEMENT_INTERVAL_SECONDS: float = 30.0
    RAPID_MOVEMENT_ENABLED: bool = True
    RAPID_MOVEMENT_SPEED: float = 2.5             # body heights per second
    RAPID_MOVEMENT_MIN_SECONDS: float = 1.0
    PHONE_DETECTION_ENABLED: bool = False         # experimental, off by default
    PHONE_MIN_SECONDS: float = 3.0

    # --- Delivery queue ---
    QUEUE_BATCH_SIZE: int = 100
    QUEUE_MAX_EVENTS: int = 100_000
    DELIVERY_MAX_BACKOFF_SECONDS: float = 60.0
    DEAD_LETTER_RETENTION_DAYS: int = 7

    @property
    def queue_path(self) -> Path:
        return self.DATA_DIR / "event_queue.db"

    @property
    def biometrics_dir(self) -> Path:
        return self.DATA_DIR / "biometrics"

    def model_path(self, name: str) -> Path:
        p = Path(name)
        return p if p.is_absolute() else self.MODELS_DIR / p


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
