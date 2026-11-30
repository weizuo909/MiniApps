from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.engine.models import SheetInfo
from app.engine.office import ExcelSession, short_error
from app.engine.sheets import default_selection


class SheetDialog(QDialog):
    def __init__(self, parent: QWidget, path_name: str, sheets: list[SheetInfo], selected: list[str] | None, source) -> None:
        super().__init__(parent)
        self.setWindowTitle("选择工作表")
        self.setMinimumWidth(460)
        self.resize(520, 480)
        self.source = source
        self.sheets = list(sheets)
        self._selected = list(default_selection(sheets) if selected is None else selected)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)
        title = QLabel(path_name)
        title.setObjectName("cardTitle")
        title.setWordWrap(True)
        root.addWidget(title)
        hint = QLabel("勾选要导出的工作表。导出时按页宽缩放，列不会超出纸张，行多则自动分页。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        buttons = QHBoxLayout()
        for text, handler in (
            ("全选", self._check_all),
            ("仅可见", self._check_visible),
            ("全不选", self._check_none),
        ):
            button = QPushButton(text)
            button.clicked.connect(handler)
            buttons.addWidget(button)
        buttons.addStretch(1)
        self.btn_read = QPushButton("从 Excel 读取")
        self.btn_read.clicked.connect(self._read_from_excel)
        buttons.addWidget(self.btn_read)
        root.addLayout(buttons)

        self.list = QListWidget()
        self.list.setObjectName("sheetList")
        root.addWidget(self.list, 1)
        self._fill()

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self._accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

    def selected_names(self) -> list[str]:
        names: list[str] = []
        for index in range(self.list.count()):
            item = self.list.item(index)
            if item.checkState() == Qt.CheckState.Checked:
                names.append(str(item.data(Qt.ItemDataRole.UserRole)))
        return names

    def _fill(self) -> None:
        self.list.clear()
        chosen = set(self._selected)
        if not self.sheets:
            empty = QListWidgetItem("还没有读到工作表。xlsb 可点“从 Excel 读取”。")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(empty)
            return
        for sheet in self.sheets:
            mark = {"hidden": "隐藏", "veryHidden": "深度隐藏"}.get(sheet.state, "")
            prefix = f"{mark} · " if mark else ""
            size = f"{sheet.rows} 行 × {sheet.cols} 列" if sheet.rows and sheet.cols else "无单元格内容"
            item = QListWidgetItem(f"{prefix}{sheet.name}    {size}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setData(Qt.ItemDataRole.UserRole, sheet.name)
            item.setCheckState(Qt.CheckState.Checked if sheet.name in chosen else Qt.CheckState.Unchecked)
            self.list.addItem(item)

    def _set_checks(self, names: set[str]) -> None:
        for index in range(self.list.count()):
            item = self.list.item(index)
            name = item.data(Qt.ItemDataRole.UserRole)
            if not name:
                continue
            item.setCheckState(Qt.CheckState.Checked if name in names else Qt.CheckState.Unchecked)

    def _check_all(self) -> None:
        self._set_checks({sheet.name for sheet in self.sheets})

    def _check_visible(self) -> None:
        self._set_checks({sheet.name for sheet in self.sheets if sheet.visible})

    def _check_none(self) -> None:
        self._set_checks(set())

    def _read_from_excel(self) -> None:
        session = ExcelSession()
        try:
            self.sheets = session.list_sheets(self.source)
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "选择工作表", short_error(exc))
            return
        finally:
            session.stop()
        self._selected = default_selection(self.sheets)
        self._fill()

    def _accept(self) -> None:
        if self.sheets and not self.selected_names():
            QMessageBox.warning(self, "选择工作表", "至少选择一个工作表。")
            return
        self.accept()
