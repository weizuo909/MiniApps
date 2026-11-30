from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.ui.window import MainWindow


def main() -> None:
    app = QApplication([])
    window = MainWindow()
    window.show()
    app.processEvents()
    print("busy", window._busy, "merge_enabled", window.btn_merge.isEnabled(), flush=True)
    print("scans", len(window.scans), "output", repr(window.output_edit.text()), flush=True)

    box = QMessageBox(window)
    box.setWindowTitle("Excel字段合并")
    box.setText("已合并 2 张表，共 5 行。")
    box.setInformativeText(r"C:\tmp\out.xlsx")
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.show()
    app.processEvents()
    print("msg_size", box.width(), box.height(), "visible", box.isVisible(), flush=True)
    print("msg_palette", box.palette().color(box.backgroundRole()).name(), flush=True)
    for lab in box.findChildren(QLabel):
        print(
            "label",
            repr(lab.text()[:40]),
            "fg",
            lab.palette().color(lab.foregroundRole()).name(),
            "bg",
            lab.palette().color(lab.backgroundRole()).name(),
            flush=True,
        )

    samples = ROOT / "samples"
    files = [samples / "门店A-销售.xlsx", samples / "门店B-销售.xlsx"]
    window._ingest_paths(files)
    for _ in range(50):
        app.processEvents()
        if not window._busy and window.scans:
            break
        QTimer.singleShot(20, lambda: None)
        app.processEvents()
        app.thread().msleep(20)
    print("after_ingest busy", window._busy, "scans", len(window.scans), "fields", window.field_table.rowCount(), flush=True)
    print("bindings", len(window._current_bindings()), "output", window.output_edit.text(), flush=True)
    print("log", window.log.toPlainText()[-400:], flush=True)

    out = ROOT / "samples" / "_generated" / "diag-merge.xlsx"
    if out.exists():
        out.unlink()
    window.output_edit.setText(str(out))

    def dismiss_boxes() -> None:
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QMessageBox) and widget.isVisible():
                print("dismiss", widget.text(), flush=True)
                widget.accept()

    timer = QTimer()
    timer.timeout.connect(dismiss_boxes)
    timer.start(80)

    window._merge()
    for _ in range(80):
        app.processEvents()
        dismiss_boxes()
        if not window._busy and (out.exists() or "失败" in window.log.toPlainText() or "已写出" in window.log.toPlainText()):
            break
        app.thread().msleep(50)
    timer.stop()
    print("after_merge busy", window._busy, "exists", out.exists() if out.parent.exists() else False, flush=True)
    print("status", window.statusBar().currentMessage(), flush=True)
    print("log2", window.log.toPlainText()[-500:], flush=True)
    app.quit()


if __name__ == "__main__":
    main()
