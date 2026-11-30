from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent

from app.engine.sheets import list_sheets
from app.ui.sheets_dialog import SheetDialog
from app.ui.window import MainWindow, reorder_rows
from tests.helpers import make_image, make_wide_workbook


def _widget_rect(widget, root):
    origin = widget.mapTo(root, widget.rect().topLeft())
    return widget.rect().translated(origin)


def test_window_lists_files_and_sheet_choice(qapp, settings_file, tmp_path: Path) -> None:
    source = tmp_path / "宽表.xlsx"
    image = tmp_path / "图.png"
    make_wide_workbook(source, rows=4)
    make_image(image, (200, 120), (20, 80, 90), "IMG")
    window = MainWindow()
    window.add_paths([str(source), str(image), str(tmp_path / "缺失.txt")])
    window.wait_until_idle()
    assert [job.path.name for job in window.jobs] == ["宽表.xlsx", "图.png"]
    excel = window.jobs[0]
    assert excel.scanned
    assert excel.selected == ["宽表", "第二张"]
    assert window.table.rowCount() == 2
    assert window.findChild(type(window.btn_convert), "btnConvert") is not None
    assert window.findChild(type(window.btn_merge), "btnMerge") is not None
    dialog = SheetDialog(window, source.name, list_sheets(source), None, source)
    assert "不要" not in dialog.selected_names()
    assert "宽表" in dialog.selected_names()
    window.close()


def test_dropped_images_follow_name_order(qapp, settings_file, tmp_path: Path) -> None:
    anchor = tmp_path / "封面.pdf"
    anchor.write_bytes(b"%PDF-1.4")
    for name in ("10.png", "2.png", "1.png"):
        make_image(tmp_path / name, (80, 60), (10, 20, 30), "N")
    window = MainWindow()
    window.resize(1100, 760)
    window.show()
    qapp.processEvents()
    window.add_paths([str(anchor), str(tmp_path / "10.png"), str(tmp_path / "2.png"), str(tmp_path / "1.png")])
    assert [job.path.name for job in window.jobs] == ["封面.pdf", "1.png", "2.png", "10.png"]
    desc = window.combo_name_order.findData("desc")
    window.combo_name_order.setCurrentIndex(desc)
    qapp.processEvents()
    assert [job.path.name for job in window.jobs] == ["封面.pdf", "10.png", "2.png", "1.png"]
    window.close()


def test_reorder_rows_keeps_relative_order() -> None:
    updated, rows = reorder_rows(["a", "b", "c", "d"], [0, 2], 4)
    assert updated == ["b", "d", "a", "c"]
    assert rows == [2, 3]
    same, same_rows = reorder_rows(["a", "b", "c"], [0], 1)
    assert same == ["a", "b", "c"]
    assert same_rows == [0]
    head, head_rows = reorder_rows(["a", "b", "c"], [2], 0)
    assert head == ["c", "a", "b"]
    assert head_rows == [0]


def test_drag_move_reorders_jobs_without_losing_state(qapp, settings_file, tmp_path: Path) -> None:
    source = tmp_path / "宽表.xlsx"
    image = tmp_path / "图.png"
    anchor = tmp_path / "封面.pdf"
    make_wide_workbook(source, rows=2)
    make_image(image, (40, 40), (10, 20, 30), "A")
    anchor.write_bytes(b"%PDF-1.4")
    window = MainWindow()
    window.add_paths([str(anchor), str(source), str(image)])
    window.wait_until_idle()
    assert [job.path.name for job in window.jobs] == ["封面.pdf", "宽表.xlsx", "图.png"]
    window.jobs[2].included = False
    excel_sheets = list(window.jobs[1].selected or [])
    window._apply_row_move([2, 0], 3)
    assert [job.path.name for job in window.jobs] == ["宽表.xlsx", "封面.pdf", "图.png"]
    assert window.jobs[0].selected == excel_sheets
    assert window.jobs[2].included is False
    assert window.jobs[2].kind == "image"
    assert window.table.item(2, 0).checkState() == Qt.CheckState.Unchecked
    assert window.table.item(2, 0).flags() & Qt.ItemFlag.ItemIsDragEnabled
    selected = sorted({index.row() for index in window.table.selectedIndexes()})
    assert selected == [1, 2]
    window.close()


def test_table_still_accepts_external_file_drops(qapp, settings_file, tmp_path: Path) -> None:
    image = tmp_path / "外部.png"
    make_image(image, (40, 30), (8, 8, 8), "B")
    window = MainWindow()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(image))])
    enter = QDragEnterEvent(
        QPoint(12, 12),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    window.table.dragEnterEvent(enter)
    assert enter.isAccepted()
    drop = QDropEvent(
        QPoint(12, 12),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    window.table.dropEvent(drop)
    qapp.processEvents()
    assert [job.path.name for job in window.jobs] == ["外部.png"]
    window.close()


def test_insertion_row_follows_pointer(qapp, settings_file, tmp_path: Path) -> None:
    first = tmp_path / "一.png"
    second = tmp_path / "二.png"
    make_image(first, (20, 20), (1, 2, 3), "1")
    make_image(second, (20, 20), (4, 5, 6), "2")
    window = MainWindow()
    window.resize(1100, 760)
    window.show()
    window.add_paths([str(first), str(second)])
    qapp.processEvents()
    table = window.table
    rect = table.visualRect(table.model().index(1, 1))
    assert rect.height() > 8
    above = QDropEvent(
        QPoint(rect.center().x(), rect.top() + 1),
        Qt.DropAction.MoveAction,
        QMimeData(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    below = QDropEvent(
        QPoint(rect.center().x(), rect.bottom() - 1),
        Qt.DropAction.MoveAction,
        QMimeData(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    assert table.insertion_row(above) == 1
    assert table.insertion_row(below) == 2
    window.close()


def test_main_controls_fit_without_overlap(qapp, settings_file, tmp_path: Path) -> None:
    from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QRadioButton

    image = tmp_path / "图.png"
    make_image(image, (80, 40), (20, 30, 40), "A")
    window = MainWindow()
    window.resize(1100, 760)
    window.show()
    window.add_paths([str(image)])
    qapp.processEvents()
    names = [
        "btnAddFiles",
        "btnAddFolder",
        "btnSheets",
        "btnConvert",
        "btnMerge",
        "comboNameOrder",
        "comboPaper",
        "comboOrientation",
        "editMergeName",
        "editOutput",
        "radioBeside",
        "radioFolder",
        "checkFitOne",
        "checkOverwrite",
        "appTitle",
        "appSubtitle",
    ]
    rects = []
    for name in names:
        widget = window.findChild(QLabel, name) or window.findChild(QPushButton, name) or window.findChild(QComboBox, name)
        if widget is None:
            widget = window.findChild(QRadioButton, name) or window.findChild(QCheckBox, name) or window.findChild(QLineEdit, name)
        assert widget is not None and widget.isVisible(), name
        needed = widget.heightForWidth(max(1, widget.width())) if isinstance(widget, QLabel) else widget.sizeHint().height()
        assert widget.height() + 2 >= needed, name
        assert widget.height() >= widget.fontMetrics().height(), name
        assert widget.width() >= 24, name
        rect = _widget_rect(widget, window)
        assert window.rect().adjusted(-1, -1, 1, 1).contains(rect), name
        rects.append(rect)
    for left in range(len(rects)):
        for right in range(left + 1, len(rects)):
            overlap = rects[left].intersected(rects[right])
            assert overlap.width() <= 1 or overlap.height() <= 1
    header = window.table.horizontalHeader()
    assert header.height() >= header.fontMetrics().height()
    window.close()
