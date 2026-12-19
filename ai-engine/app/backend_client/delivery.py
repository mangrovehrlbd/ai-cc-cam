"""Background delivery of queued events to the backend with retry/backoff."""

import logging
import threading
import time

from app.backend_client.client import AuthError, BackendClient, RequestRejected, TransientError
from app.event_processing.queue import EventQueue, QueuedEvent

logger = logging.getLogger(__name__)


class DeliveryWorker:
    def __init__(self, queue: EventQueue, client: BackendClient, *, batch_size: int = 100,
                 max_backoff: float = 60.0):
        self.queue = queue
        self.client = client
        self.batch_size = batch_size
        self.max_backoff = max_backoff
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.delivered = 0
        self.dead = 0
        self.online: bool | None = None
        self.last_success_at: float | None = None
        self.last_error: str | None = None

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="event-delivery", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self.queue.wakeup.set()
        if self._thread:
            self._thread.join(timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                sent = self.process_once()
            except Exception:
                logger.exception("Delivery loop error")
                sent = 0
            if sent == 0:
                wait = self.queue.next_due_in()
                self.queue.wakeup.wait(timeout=min(5.0, wait if wait is not None else 5.0))
                self.queue.wakeup.clear()

    # ------------------------------------------------------------------ core
    def _backoff(self, attempts: int) -> float:
        return min(self.max_backoff, 1.0 * (2 ** min(attempts, 10)))

    def _fail_transient(self, items: list[QueuedEvent], error: str) -> None:
        if self.online is not False:
            logger.warning("Backend unreachable (%s); events kept in local queue", error)
        self.online = False
        self.last_error = error
        delay = self._backoff(max(i.attempts for i in items))
        self.queue.retry_later([i.row_id for i in items], delay, error)

    def _attach_evidence(self, items: list[QueuedEvent]) -> bool:
        """Upload pending evidence; returns False if the backend is unreachable."""
        for item in items:
            if not item.evidence or item.payload.get("evidence_reference"):
                continue
            try:
                ref = self.client.upload_evidence(item.payload["camera_id"], item.evidence)
                item.payload["evidence_reference"] = ref
            except TransientError as exc:
                self._fail_transient(items, str(exc))
                return False
            except (RequestRejected, AuthError) as exc:
                logger.warning("Evidence for %s not stored: %s", item.event_id, exc)
            item.evidence = None
            self.queue.update_payload(item.row_id, item.payload, drop_evidence=True)
        return True

    def _apply_results(self, items: list[QueuedEvent], results: list[dict]) -> None:
        by_id = {i.event_id: i for i in items}
        done = []
        for r in results:
            item = by_id.get(r.get("event_id"))
            if item is None:
                continue
            if r.get("status") in ("created", "duplicate"):
                done.append(item.row_id)
            else:
                self.queue.dead_letter(item.row_id, r.get("error") or "rejected by backend")
                self.dead += 1
                logger.warning("Event %s rejected by backend: %s", item.event_id, r.get("error"))
        self.queue.delete(done)
        self.delivered += len(done)

    def process_once(self) -> int:
        items = self.queue.due(self.batch_size)
        if not items:
            return 0
        if not self._attach_evidence(items):
            return 0
        try:
            response = self.client.send_events([i.payload for i in items])
        except TransientError as exc:
            self._fail_transient(items, str(exc))
            return 0
        except AuthError as exc:
            logger.error("Backend rejected the API key: check BACKEND_API_KEY (%s)", exc)
            self.online, self.last_error = False, str(exc)
            self.queue.retry_later([i.row_id for i in items], self.max_backoff, str(exc))
            return 0
        except RequestRejected:
            return self._send_individually(items)
        self.online, self.last_success_at = True, time.time()
        self._apply_results(items, response.get("results", []))
        return len(items)

    def _send_individually(self, items: list[QueuedEvent]) -> int:
        """A batch failed validation: isolate the bad event(s)."""
        sent = 0
        for item in items:
            try:
                result = self.client.send_event(item.payload)
            except TransientError as exc:
                self._fail_transient([item], str(exc))
                continue
            except AuthError as exc:
                self.queue.retry_later([item.row_id], self.max_backoff, str(exc))
                continue
            except RequestRejected as exc:
                self.queue.dead_letter(item.row_id, f"{exc}: {exc.body}")
                self.dead += 1
                continue
            self._apply_results([item], [result])
            sent += 1
        if sent:
            self.online, self.last_success_at = True, time.time()
        return sent

    def snapshot(self) -> dict:
        return {"online": self.online, "delivered": self.delivered, "dead_lettered": self.dead,
                "last_success_at": self.last_success_at, "last_error": self.last_error, **self.queue.stats()}
