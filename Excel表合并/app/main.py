from __future__ import annotations

import os
import sys
from pathlib import Path

# Per-monitor DPI before any window is created.
os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import APP_ID, APP_NAME  # noqa: E402
from app.paths import icon_path  # noqa: E402
from app.ui.window import MainWindow  # noqa: E402


def main() -> int:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setApplicationName(APP_NAME)
    QApplication.setOrganizationName(APP_ID)
    app = QApplication(sys.argv)
    app.setApplicationDisplayName(APP_NAME)
    ico = icon_path()
    if ico.exists():
        app.setWindowIcon(QIcon(str(ico)))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
