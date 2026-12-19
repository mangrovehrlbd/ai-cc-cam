"""Frame capture: webcam / USB / RTSP / video file, with reconnection and a shared stream registry.

* One CaptureWorker thread per physical stream. It keeps only the most recent frame
  (no growing buffer), so slow processing never builds latency — older frames are dropped.
* Lost streams are reopened with exponential backoff.
* StreamRegistry reference-counts workers so the same source is never opened twice.
"""

import logging
import platform
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np

logger = logging.getLogger(__name__)


class VideoSource(Protocol):
    def isOpened(self) -> bool: ...  # noqa: N802
    def read(self) -> tuple[bool, np.ndarray | None]: ...
    def release(self) -> None: ...
    def get(self, prop: int) -> float: ...


def resolve_source(camera_type: str, source_identifier: str | None, stream_url: str | None) -> int | str:
    """Return what cv2.VideoCapture should open. Webcams use a device index; IP cameras the RTSP URL."""
    if camera_type == "IP_CAMERA":
        if not stream_url:
            raise ValueError("IP camera has no stream URL")
        return stream_url
    if source_identifier is None or source_identifier == "":
        raise ValueError("camera has no source_identifier")
    if source_identifier.strip().isdigit():
        return int(source_identifier.strip())
    return source_identifier  # device path, video file (testing) or stream URL


def open_capture(source: int | str, width: int, height: int, fps: int) -> VideoSource:
    if isinstance(source, int):
        backend = cv2.CAP_DSHOW if platform.system() == "Windows" else cv2.CAP_ANY
        cap = cv2.VideoCapture(source, backend)
        if not cap.isOpened() and backend != cv2.CAP_ANY:
            cap = cv2.VideoCapture(source)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        cap.set(cv2.CAP_PROP_FPS, fps)
    elif str(source).lower().startswith(("rtsp://", "rtsps://", "http://", "https://")):
        cap = cv2.VideoCapture(str(source), cv2.CAP_FFMPEG)
    else:
        cap = cv2.VideoCapture(str(source))
    try:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    except Exception:  # not supported by every backend
        pass
    return cap


def is_file_source(source: int | str) -> bool:
    return isinstance(source, str) and Path(source).suffix.lower() in {".mp4", ".avi", ".mkv", ".mov", ".m4v"}


@dataclass
class Frame:
    image: np.ndarray
    timestamp: float  # wall-clock time the frame was captured (epoch seconds)
    seq: int


@dataclass
class CaptureStats:
    connected: bool = False
    connected_since: float | None = None
    disconnected_since: float | None = None
    last_frame_at: float | None = None
    frames_read: int = 0
    reconnects: int = 0
    resolution: str | None = None
    measured_fps: float = 0.0
    last_error: str | None = None
    _fps_window: list[float] = field(default_factory=list, repr=False)


class CaptureWorker:
    def __init__(
        self,
        source: int | str,
        *,
        width: int = 640,
        height: int = 480,
        fps: int = 15,
        opener: Callable[..., VideoSource] = open_capture,
        reconnect_initial: float = 1.0,
        reconnect_max: float = 30.0,
        max_read_failures: int = 10,
        loop_video: bool = True,
        name: str = "capture",
    ):
        self.source = source
        self.width, self.height, self.fps = width, height, fps
        self._opener = opener
        self._reconnect_initial = reconnect_initial
        self._reconnect_max = reconnect_max
        self._max_read_failures = max_read_failures
        self._loop_video = loop_video
        self._is_file = is_file_source(source)
        self.name = name
        self.stats = CaptureStats(disconnected_since=time.time())
        self._latest: Frame | None = None
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._cap: VideoSource | None = None
        self._seq = 0

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"{self.name}-capture", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout)
        self._release()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    # ------------------------------------------------------------------ consumer API
    def latest(self, newer_than: int = -1, timeout: float = 1.0) -> Frame | None:
        """Most recent frame with seq > newer_than, waiting up to `timeout` seconds."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while not self._stop.is_set():
                if self._latest is not None and self._latest.seq > newer_than:
                    return self._latest
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
        return None

    # ------------------------------------------------------------------ internals
    def _release(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None

    def _mark_disconnected(self, reason: str) -> None:
        if self.stats.connected:
            logger.warning("[%s] stream lost: %s", self.name, reason)
        self.stats.connected = False
        self.stats.last_error = reason
        if self.stats.disconnected_since is None:
            self.stats.disconnected_since = time.time()

    def _open(self) -> bool:
        try:
            cap = self._opener(self.source, self.width, self.height, self.fps)
        except Exception as exc:
            self._mark_disconnected(f"open failed: {exc.__class__.__name__}")
            return False
        if not cap.isOpened():
            cap.release()
            self._mark_disconnected("source could not be opened")
            return False
        self._cap = cap
        return True

    def _run(self) -> None:
        backoff = self._reconnect_initial
        failures = 0
        file_interval = 0.0
        while not self._stop.is_set():
            if self._cap is None:
                if not self._open():
                    self._stop.wait(backoff)
                    backoff = min(backoff * 2, self._reconnect_max)
                    continue
                if self.stats.frames_read:
                    self.stats.reconnects += 1
                backoff = self._reconnect_initial
                failures = 0
                if self._is_file:
                    file_fps = self._cap.get(cv2.CAP_PROP_FPS) or self.fps
                    file_interval = 1.0 / max(1.0, file_fps)

            started = time.monotonic()
            ok, image = self._cap.read()
            if not ok or image is None:
                if self._is_file and self._loop_video:
                    self._release()  # rewind by reopening
                    continue
                failures += 1
                if failures >= self._max_read_failures:
                    self._mark_disconnected("read failures")
                    self._release()
                else:
                    self._stop.wait(0.05)
                continue

            failures = 0
            now = time.time()
            if not self.stats.connected:
                self.stats.connected = True
                self.stats.connected_since = now
                self.stats.disconnected_since = None
                self.stats.last_error = None
                logger.info("[%s] stream connected (%dx%d)", self.name, image.shape[1], image.shape[0])
            self.stats.frames_read += 1
            self.stats.last_frame_at = now
            self.stats.resolution = f"{image.shape[1]}x{image.shape[0]}"
            window = self.stats._fps_window
            window.append(now)
            while window and window[0] < now - 2.0:
                window.pop(0)
            self.stats.measured_fps = round(len(window) / 2.0, 1)
            with self._cond:
                self._seq += 1
                self._latest = Frame(image=image, timestamp=now, seq=self._seq)
                self._cond.notify_all()
            if self._is_file:  # play files at their natural speed
                self._stop.wait(max(0.0, file_interval - (time.monotonic() - started)))
        self._release()

    def snapshot(self) -> dict[str, Any]:
        s = self.stats
        return {
            "connected": s.connected,
            "measured_fps": s.measured_fps,
            "frames_read": s.frames_read,
            "reconnects": s.reconnects,
            "resolution": s.resolution,
            "last_frame_at": s.last_frame_at,
            "disconnected_since": s.disconnected_since,
            "last_error": s.last_error,
        }


class StreamRegistry:
    """Shares one CaptureWorker per physical source across consumers."""

    def __init__(self, factory: Callable[[str, int | str], CaptureWorker]):
        self._factory = factory
        self._workers: dict[str, tuple[CaptureWorker, int]] = {}
        self._lock = threading.Lock()

    def acquire(self, key: str, source: int | str) -> CaptureWorker:
        with self._lock:
            if key in self._workers:
                worker, refs = self._workers[key]
                self._workers[key] = (worker, refs + 1)
                return worker
            worker = self._factory(key, source)
            worker.start()
            self._workers[key] = (worker, 1)
            return worker

    def release(self, key: str) -> None:
        with self._lock:
            if key not in self._workers:
                return
            worker, refs = self._workers[key]
            if refs > 1:
                self._workers[key] = (worker, refs - 1)
                return
            del self._workers[key]
        worker.stop()

    def stop_all(self) -> None:
        with self._lock:
            workers = [w for w, _ in self._workers.values()]
            self._workers.clear()
        for w in workers:
            w.stop()

    def __len__(self) -> int:
        return len(self._workers)


def list_local_devices(max_index: int = 5) -> list[dict[str, Any]]:
    """Probe local webcam indices (used by the webcam test tool)."""
    found = []
    for idx in range(max_index):
        cap = open_capture(idx, 640, 480, 15)
        try:
            if cap.isOpened():
                ok, frame = cap.read()
                found.append({"index": idx, "readable": bool(ok),
                              "resolution": f"{frame.shape[1]}x{frame.shape[0]}" if ok else None})
        finally:
            cap.release()
    return found
