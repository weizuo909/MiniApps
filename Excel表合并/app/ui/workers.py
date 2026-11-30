from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from app.engine.mapping import suggest_bindings
from app.engine.merge import MergeResult, run_merge
from app.engine.models import FieldBinding, MergeOptions, SheetRef
from app.engine.scan import scan_sheet
from app.engine.write import write_workbook


class EngineWorker(QObject):
    scanned = Signal(list, list)
    previewed = Signal(object)
    merged = Signal(object, str)
    failed = Signal(str)
    status = Signal(str)

    def scan(self, refs: list[SheetRef], auto_header: bool) -> None:
        try:
            self.status.emit("正在识别工作表字段…")
            scans = [scan_sheet(ref, auto_header=auto_header) for ref in refs]
            bindings = suggest_bindings([item for item in scans if not item.error])
            self.scanned.emit(scans, bindings)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))

    def preview(self, scans, bindings: list[FieldBinding], options: MergeOptions) -> None:
        try:
            self.status.emit("正在生成预览…")
            result = run_merge(scans, bindings, options)
            self.previewed.emit(result)
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))

    def merge(self, scans, bindings: list[FieldBinding], options: MergeOptions, output: Path) -> None:
        try:
            self.status.emit("正在合并并写出文件…")
            result: MergeResult = run_merge(scans, bindings, options)
            path = write_workbook(result.frame, output, options.output_sheet)
            self.merged.emit(result, str(path))
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc))
