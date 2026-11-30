from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from app.engine.mapping import suggest_bindings
from app.engine.models import SheetRef
from app.engine.scan import scan_sheet
from app.ui.window import MainWindow

_APP = None


def _app() -> QApplication:
    global _APP
    _APP = QApplication.instance() or QApplication([])
    return _APP


def test_current_bindings_after_scan_does_not_raise(tmp_path: Path):
    _app()
    book = tmp_path / "a.xlsx"
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "销售"
    ws.append(["商品", "金额"])
    ws.append(["茶叶", 80])
    wb.save(book)

    window = MainWindow()
    scan = scan_sheet(SheetRef(book, "销售"))
    window._fill_bindings([scan], suggest_bindings([scan]))
    bindings = window._current_bindings()
    assert bindings
    assert bindings[0].output_name == "商品"
    assert any(bindings[0].sources.values())


def test_merge_click_writes_file(tmp_path: Path):
    app = _app()
    from openpyxl import Workbook
    from PySide6.QtCore import QEventLoop, QTimer

    src = tmp_path / "门店.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "销售"
    ws.append(["商品", "金额"])
    ws.append(["茶叶", 80])
    wb.save(src)

    window = MainWindow()
    assert window._add_workbook(src) >= 1
    scan = scan_sheet(SheetRef(src, "销售"))
    assert scan.error is None
    window.scans = {scan.key: scan}
    window._fill_bindings([scan], suggest_bindings([scan]))
    assert window._current_bindings()

    out = tmp_path / "merged.xlsx"
    window.output_edit.setText(str(out))

    def dismiss() -> None:
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                widget.accept()

    loop = QEventLoop()
    ticker = QTimer()
    ticker.timeout.connect(lambda: (dismiss(), out.exists() and (not window._busy) and loop.quit()))
    ticker.start(50)
    QTimer.singleShot(8000, loop.quit)
    window._start_job("merge")
    loop.exec()
    ticker.stop()
    assert out.exists()
    assert "已写出" in window.log.toPlainText()
