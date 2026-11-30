from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from app.engine.batch import run_batch
from app.engine.models import JobSpec, Options
from app.engine.sheets import list_sheets


class ScanWorker(QObject):
    ready = Signal(str, object)
    done = Signal()

    def __init__(self, items: list[tuple[str, str]]) -> None:
        super().__init__()
        self.items = items

    def run(self) -> None:
        for job_id, path in self.items:
            try:
                self.ready.emit(job_id, list_sheets(Path(path)))
            except Exception as exc:  # noqa: BLE001
                self.ready.emit(job_id, exc)
        self.done.emit()


class BatchWorker(QObject):
    log = Signal(str)
    file_status = Signal(str, str, str)
    progress = Signal(int, int)
    finished = Signal(object)

    def __init__(self, jobs: list[JobSpec], options: Options, cancel: threading.Event) -> None:
        super().__init__()
        self.jobs = jobs
        self.options = options
        self.cancel = cancel

    def run(self) -> None:
        result = run_batch(
            self.jobs,
            self.options,
            on_log=self.log.emit,
            on_file=self.file_status.emit,
            on_progress=self.progress.emit,
            cancel=self.cancel,
        )
        self.finished.emit(result)
