from __future__ import annotations

import time
import threading
from collections import deque
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .database import Database
from .pipeline import OCRPipeline


class ProcessingWorker(QThread):
    status_message = Signal(str)
    log_message = Signal(str)
    queue_changed = Signal()
    document_processed = Signal(str)

    def __init__(self, pipeline: OCRPipeline, db: Database) -> None:
        super().__init__()
        self.pipeline = pipeline
        self.db = db
        self._queue: deque[tuple[Path, bool, int | None]] = deque()
        self._queued_keys: set[str] = set()
        self._queue_lock = threading.RLock()
        self._running = True
        self._paused = False
        self._scan_requested = True
        self._last_scan = 0.0
        self._active_item: tuple[Path, bool, int | None] | None = None

    def stop(self) -> None:
        self._running = False

    def pause(self) -> None:
        self._paused = True
        self.status_message.emit("Queue paused")
        self.log_message.emit("Queue paused")

    def resume(self) -> None:
        self._paused = False
        self.status_message.emit("Queue resumed")
        self.log_message.emit("Queue resumed")

    def request_scan(self) -> None:
        self._scan_requested = True
        self.status_message.emit("Scan requested")
        self.log_message.emit("Scan requested")

    def clear_queue(self) -> int:
        with self._queue_lock:
            removed = len(self._queue)
            self._queue.clear()
            self._queued_keys.clear()
        self._scan_requested = False
        self.queue_changed.emit()
        self.status_message.emit(f"Cleared {removed} queued item(s)")
        self.log_message.emit(f"Cleared {removed} queued item(s)")
        return removed

    def remove_queued_paths(self, paths: list[str]) -> int:
        normalized_paths = {str(Path(path).expanduser().resolve()) for path in paths}
        if not normalized_paths:
            return 0

        with self._queue_lock:
            kept: deque[tuple[Path, bool, int | None]] = deque()
            removed = 0
            self._queued_keys.clear()
            while self._queue:
                path, force, page_number = self._queue.popleft()
                normalized = str(path.expanduser().resolve())
                if normalized in normalized_paths:
                    removed += 1
                    continue
                kept.append((path, force, page_number))
                self._queued_keys.add(f"{normalized}|{force}|{page_number}")
            self._queue = kept
        if removed:
            self.queue_changed.emit()
            self.log_message.emit(f"Removed {removed} queued item(s) for deleted document(s)")
        return removed

    def enqueue_path(self, path: str | Path, *, force: bool = False, page_number: int | None = None) -> None:
        normalized = str(Path(path).expanduser().resolve())
        key = f"{normalized}|{force}|{page_number}"
        with self._queue_lock:
            if key in self._queued_keys:
                return
            self._queue.append((Path(normalized), force, page_number))
            self._queued_keys.add(key)
        self.queue_changed.emit()

    def run(self) -> None:
        while self._running:
            try:
                if not self._paused and (self._scan_requested or time.time() - self._last_scan >= self.pipeline.config.watch_interval_seconds):
                    self._scan_requested = False
                    self._last_scan = time.time()
                    self.log_message.emit("Scanning watch folders for new files...")
                    candidates = self.pipeline.discover_candidates()
                    self.status_message.emit(f"Scan complete: found {len(candidates)} new file(s)")
                    self.log_message.emit(f"Scan complete: found {len(candidates)} new file(s)")
                    for candidate in candidates:
                        self.enqueue_path(candidate)
                    self.queue_changed.emit()

                if self._paused:
                    self.msleep(400)
                    continue

                with self._queue_lock:
                    if not self._queue:
                        path = None
                    else:
                        path, force, page_number = self._queue.popleft()
                        key = f"{path}|{force}|{page_number}"
                        self._queued_keys.discard(key)
                if path is None:
                    self.msleep(400)
                    continue
                self.queue_changed.emit()

                job_id = self.db.create_job(str(path), status="running")
                self.status_message.emit(f"Processing {path.name}")
                self.log_message.emit(f"Processing {path}")
                self._active_item = (path, force, page_number)
                try:
                    if page_number is None:
                        self.pipeline.process_path(path, force=force)
                    else:
                        self.pipeline.reprocess_page(str(path), page_number)
                    self.db.update_job(job_id, status="done", attempt_count=1, finished=True)
                    self.status_message.emit(f"Done: {path.name}")
                    self.log_message.emit(f"Done: {path}")
                    self.document_processed.emit(str(path))
                except Exception as exc:  # pragma: no cover - runtime safeguard
                    self.db.update_job(job_id, status="failed", attempt_count=1, last_error=str(exc), finished=True)
                    self.status_message.emit(f"Failed: {path.name} - {exc}")
                    self.log_message.emit(f"Failed: {path} - {exc}")
                finally:
                    self._active_item = None
            except Exception as exc:  # pragma: no cover - runtime safeguard
                self.status_message.emit(f"Worker loop error: {exc}")
                self.log_message.emit(f"Worker loop error: {exc}")
                self.msleep(700)

    def pending_items(self) -> list[tuple[str, bool, int | None]]:
        with self._queue_lock:
            return [(str(path), force, page_number) for path, force, page_number in list(self._queue)]

    def active_item(self) -> tuple[str, bool, int | None] | None:
        if self._active_item is None:
            return None
        path, force, page_number = self._active_item
        return str(path), force, page_number
