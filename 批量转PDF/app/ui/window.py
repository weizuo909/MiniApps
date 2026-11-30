from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QItemSelection, QItemSelectionModel, QThread, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices, QDragEnterEvent, QDragMoveEvent, QDropEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, __version__
from app.engine.files import arrange_by_image_name, collect_files
from app.engine.models import PAPER_LABELS, JobSpec, Options, SheetInfo, kind_label, kind_of
from app.engine.office import engine_summary
from app.engine.sheets import default_selection, sheet_summary
from app.paths import icon_path, logo_path
from app.settings import clamp_geometry, load_settings, save_settings
from app.ui.sheets_dialog import SheetDialog
from app.ui.styles import APP_QSS
from app.ui.workers import BatchWorker, ScanWorker

FILE_FILTER = "可转换文件 (*.xlsx *.xlsm *.xlsb *.xls *.xltx *.xltm *.xlt *.docx *.docm *.doc *.rtf *.odt *.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp *.gif *.pdf)"
_ROW_FLAGS = (
    Qt.ItemFlag.ItemIsEnabled
    | Qt.ItemFlag.ItemIsSelectable
    | Qt.ItemFlag.ItemIsDragEnabled
)


def reorder_rows(items: list, selected: list[int], insert_at: int) -> tuple[list, list[int]]:
    """把选中行按原相对顺序挪到 insert_at。insert_at 是挪动前的位置，等于行数时放到末尾。"""
    count = len(items)
    chosen = [index for index in sorted(set(selected)) if 0 <= index < count]
    if not chosen:
        return list(items), []
    insert_at = max(0, min(int(insert_at), count))
    chosen_set = set(chosen)
    moving = [items[index] for index in chosen]
    removed_before = sum(1 for index in chosen if index < insert_at)
    target = insert_at - removed_before
    remaining = [item for index, item in enumerate(items) if index not in chosen_set]
    target = max(0, min(target, len(remaining)))
    updated = remaining[:target] + moving + remaining[target:]
    return updated, list(range(target, target + len(moving)))


class FileTable(QTableWidget):
    """文件列表。内部拖动只改行顺序；从资源管理器拖入的文件仍交给主窗口添加。"""

    rows_reordered = Signal(object, int)
    files_dropped = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, 5, parent)
        self._drag_rows: list[int] = []
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragDropOverwriteMode(False)
        self.setDropIndicatorShown(True)

    def startDrag(self, supportedActions: Qt.DropActions) -> None:
        self._drag_rows = sorted({index.row() for index in self.selectedIndexes()})
        try:
            super().startDrag(supportedActions)
        finally:
            self._drag_rows = []

    def insertion_row(self, event: QDropEvent) -> int:
        pos = event.position().toPoint()
        index = self.indexAt(pos)
        if not index.isValid() or not self.viewport().rect().contains(pos):
            return self.rowCount()
        rect = self.visualRect(index)
        margin = max(2, min(12, round(rect.height() / 5.5)))
        row = index.row()
        if pos.y() - rect.top() < margin:
            return row
        if rect.bottom() - pos.y() < margin:
            return row + 1
        if pos.y() < rect.center().y():
            return row
        return row + 1

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.source() is self:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        if self._local_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        if event.source() is self:
            super().dragMoveEvent(event)
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        if self._local_paths(event):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        if event.source() is self:
            selected = list(self._drag_rows) or sorted({index.row() for index in self.selectedIndexes()})
            insert_at = self.insertion_row(event)
            # 返回 Copy 是为了阻止视图再删一次源行。真正的移动由 jobs 重排完成。
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.stopAutoScroll()
            self.rows_reordered.emit(selected, insert_at)
            return
        paths = self._local_paths(event)
        if paths:
            event.acceptProposedAction()
            self.stopAutoScroll()
            self.files_dropped.emit(paths)
            return
        event.ignore()

    def _local_paths(self, event: QDropEvent) -> list[str]:
        mime = event.mimeData()
        if mime is None or not mime.hasUrls():
            return []
        return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]


@dataclass
class UiJob:
    job_id: str
    path: Path
    kind: str
    sheets: list[SheetInfo] = field(default_factory=list)
    selected: list[str] | None = None
    scanned: bool = False
    included: bool = True
    status: str = "等待"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("mainWindow")
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.setMinimumSize(1000, 760)
        self.setStyleSheet(APP_QSS)
        self.setAcceptDrops(True)
        ico = icon_path()
        if ico.exists():
            self.setWindowIcon(QIcon(str(ico)))

        self.settings = load_settings()
        self.jobs: list[UiJob] = []
        self._busy = False
        self._persist_ready = False
        self._thread: QThread | None = None
        self._scan_thread: QThread | None = None
        self._cancel = threading.Event()
        self._last_folder: Path | None = None

        self._build()
        self._restore_geometry()
        self._append_log("就绪。把 Excel、Word、图片或 PDF 拖进来。")
        self._append_log(engine_summary())
        QTimer.singleShot(0, self._mark_persist_ready)

    def _build(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 10)
        root.setSpacing(12)
        root.addWidget(self._build_header())

        self._files_card = self._build_files_card()
        self._options_card = self._build_options_card()
        self._files_card.setMinimumWidth(520)
        self._options_card.setMinimumWidth(360)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("mainSplit")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(12)
        splitter.addWidget(self._files_card)
        splitter.addWidget(self._options_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        self._log_card = self._build_log_card()
        self._log_card.setMinimumHeight(112)
        bottom = QSplitter(Qt.Orientation.Vertical)
        bottom.setObjectName("bodySplit")
        bottom.setChildrenCollapsible(False)
        bottom.setHandleWidth(12)
        bottom.addWidget(splitter)
        bottom.addWidget(self._log_card)
        bottom.setStretchFactor(0, 4)
        bottom.setStretchFactor(1, 1)
        root.addWidget(bottom, 1)
        root.addWidget(self._build_footer())

        status = QStatusBar()
        self.progress = QProgressBar()
        self.progress.setFixedWidth(180)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        status.addPermanentWidget(self.progress)
        self.setStatusBar(status)
        self._set_status("勾选文件后转换。拖动行调整顺序，合并按列表从上到下。")

    def _build_header(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("headerBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(14)
        logo = QLabel()
        logo.setObjectName("logoLabel")
        pixmap = QPixmap(str(logo_path()))
        if not pixmap.isNull():
            ratio = max(1.0, float(self.devicePixelRatioF()))
            side = max(1, round(48 * ratio))
            scaled = pixmap.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            scaled.setDevicePixelRatio(ratio)
            logo.setPixmap(scaled)
        logo.setFixedSize(48, 48)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        titles = QVBoxLayout()
        titles.setSpacing(4)
        titles.setContentsMargins(0, 0, 0, 0)
        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        subtitle = QLabel("Excel、Word、图片和 PDF 转成 PDF。拖动行调整顺序，再按列表合并。")
        subtitle.setObjectName("appSubtitle")
        subtitle.setWordWrap(True)
        titles.addWidget(title)
        titles.addWidget(subtitle)
        layout.addLayout(titles, 1)
        return bar

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("cardTitle")
        box.addWidget(label)
        return card, box

    def _build_files_card(self) -> QFrame:
        card, box = self._card("1. 文件")
        row_actions = QHBoxLayout()
        row_actions.setSpacing(8)
        self.btn_add_files = QPushButton("添加文件")
        self.btn_add_files.setObjectName("btnAddFiles")
        self.btn_add_folder = QPushButton("添加文件夹")
        self.btn_add_folder.setObjectName("btnAddFolder")
        self.btn_sheets = QPushButton("选择工作表")
        self.btn_sheets.setObjectName("btnSheets")
        self.btn_remove = QPushButton("移除")
        self.btn_clear = QPushButton("清空")
        for button in (
            self.btn_add_files,
            self.btn_add_folder,
            self.btn_sheets,
            self.btn_remove,
            self.btn_clear,
        ):
            row_actions.addWidget(button)
        row_actions.addStretch(1)
        box.addLayout(row_actions)

        row_order = QHBoxLayout()
        row_order.setSpacing(8)
        self.btn_up = QPushButton("上移")
        self.btn_down = QPushButton("下移")
        self.btn_up.setToolTip("把选中的一行上移。也可以直接拖动行。")
        self.btn_down.setToolTip("把选中的一行下移。也可以直接拖动行。")
        row_order.addWidget(self.btn_up)
        row_order.addWidget(self.btn_down)
        row_order.addStretch(1)
        sort_label = QLabel("拖入排序")
        sort_label.setObjectName("fieldLabel")
        self.combo_name_order = QComboBox()
        self.combo_name_order.setObjectName("comboNameOrder")
        self.combo_name_order.addItem("名称递增", "asc")
        self.combo_name_order.addItem("名称递减", "desc")
        saved_order = str(self.settings.get("name_order") or "asc")
        order_index = self.combo_name_order.findData(saved_order)
        self.combo_name_order.setCurrentIndex(order_index if order_index >= 0 else 0)
        self.combo_name_order.setMinimumWidth(128)
        self.combo_name_order.setToolTip("图片按文件名排列。递增为 1、2、10，递减相反。切换后重排列表中的图片，其它文件位置不变。")
        row_order.addWidget(sort_label)
        row_order.addWidget(self.combo_name_order)
        box.addLayout(row_order)

        self.table = FileTable()
        self.table.setObjectName("tableFiles")
        self.table.setToolTip("按住一行拖到新位置。选中多行时会一起移动，并保持这些行原来的先后。")
        self.table.setHorizontalHeaderLabels(["选用", "文件", "类型", "范围", "状态"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(52)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemChanged.connect(self._on_item_changed)
        self.table.itemDoubleClicked.connect(self._on_double_click)
        self.table.rows_reordered.connect(self._apply_row_move)
        self.table.files_dropped.connect(self.add_paths)
        box.addWidget(self.table, 1)

        self.empty = QLabel("把 Excel、Word、图片或 PDF 拖到这里")
        self.empty.setObjectName("emptyHint")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setMinimumHeight(180)
        self.empty.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        box.addWidget(self.empty, 1)
        self._sync_empty()
        self.combo_name_order.currentIndexChanged.connect(self._on_name_order_changed)

        self.btn_add_files.clicked.connect(self._pick_files)
        self.btn_add_folder.clicked.connect(self._pick_folder)
        self.btn_sheets.clicked.connect(self._edit_sheets)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._clear_jobs)
        self.btn_up.clicked.connect(lambda: self._move_selected(-1))
        self.btn_down.clicked.connect(lambda: self._move_selected(1))
        return card

    def _build_options_card(self) -> QFrame:
        card, box = self._card("2. 输出")
        body = QWidget()
        body.setObjectName("optionsBody")
        body.setMinimumWidth(0)
        form = QVBoxLayout(body)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(8)
        form.addWidget(self._section_label("输出位置"))
        self.radio_beside = QRadioButton("源文件旁的「PDF输出」")
        self.radio_beside.setObjectName("radioBeside")
        self.radio_folder = QRadioButton("指定一个目录")
        self.radio_folder.setObjectName("radioFolder")
        self.output_group = QButtonGroup(self)
        self.output_group.addButton(self.radio_beside)
        self.output_group.addButton(self.radio_folder)
        if self.settings.get("output_mode") == "folder":
            self.radio_folder.setChecked(True)
        else:
            self.radio_beside.setChecked(True)
        form.addWidget(self.radio_beside)
        form.addWidget(self.radio_folder)
        form.addLayout(self._path_row())

        form.addWidget(self._section_label("页面"))
        self.combo_paper = QComboBox()
        self.combo_paper.setObjectName("comboPaper")
        self.combo_paper.addItems(list(PAPER_LABELS))
        paper = str(self.settings.get("paper") or "A4")
        if paper in PAPER_LABELS:
            self.combo_paper.setCurrentText(paper)
        self.combo_orientation = QComboBox()
        self.combo_orientation.setObjectName("comboOrientation")
        self.combo_orientation.addItem("自动", "auto")
        self.combo_orientation.addItem("纵向", "portrait")
        self.combo_orientation.addItem("横向", "landscape")
        saved_orientation = str(self.settings.get("orientation") or "auto")
        index = self.combo_orientation.findData(saved_orientation)
        self.combo_orientation.setCurrentIndex(index if index >= 0 else 0)
        form.addLayout(self._labeled_row("纸张", self.combo_paper))
        form.addLayout(self._labeled_row("方向", self.combo_orientation))

        self.check_fit_one = QCheckBox("Excel 缩进一页")
        self.check_fit_one.setObjectName("checkFitOne")
        self.check_fit_one.setToolTip("整表缩进一页。行很多时字会变小。")
        self.check_fit_one.setChecked(bool(self.settings.get("fit_one_page")))
        self.check_overwrite = QCheckBox("覆盖同名 PDF")
        self.check_overwrite.setObjectName("checkOverwrite")
        self.check_overwrite.setChecked(bool(self.settings.get("overwrite")))
        form.addWidget(self.check_fit_one)
        form.addWidget(self.check_overwrite)

        form.addWidget(self._section_label("合并"))
        self.edit_merge = QLineEdit(str(self.settings.get("merge_name") or "合并文档.pdf"))
        self.edit_merge.setObjectName("editMergeName")
        form.addLayout(self._labeled_row("文件名", self.edit_merge))

        hint = QLabel("列留在纸内，行多自动分页。原文件不会修改。合并按列表从上到下。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        hint.setMinimumWidth(0)
        hint.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        form.addWidget(hint)

        scroll = QScrollArea()
        scroll.setObjectName("optionsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(body)
        scroll.viewport().setObjectName("optionsViewport")
        box.addWidget(scroll, 1)

        self.btn_browse.clicked.connect(self._browse_output)
        self.radio_folder.toggled.connect(self._sync_output_enabled)
        self._sync_output_enabled()
        return card

    def _path_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        self.edit_output = QLineEdit(str(self.settings.get("output_dir") or ""))
        self.edit_output.setObjectName("editOutput")
        self.edit_output.setPlaceholderText("选择输出目录")
        self.btn_browse = QPushButton("浏览")
        self.btn_browse.setObjectName("btnBrowseOut")
        row.addWidget(self.edit_output, 1)
        row.addWidget(self.btn_browse)
        return row

    def _labeled_row(self, text: str, field: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._field_label(text))
        row.addWidget(field, 1)
        return row

    def _section_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        return label

    def _field_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setMinimumWidth(48)
        return label

    def _build_log_card(self) -> QFrame:
        card, box = self._card("记录")
        self.log = QPlainTextEdit()
        self.log.setObjectName("logView")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(400)
        box.addWidget(self.log, 1)
        return card

    def _build_footer(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("footerBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 10, 16, 10)
        layout.setSpacing(8)
        self.btn_open = QPushButton("打开输出目录")
        self.btn_open.setObjectName("btnOpenOut")
        self.btn_open.setEnabled(False)
        self.btn_cancel = QPushButton("停止")
        self.btn_cancel.setObjectName("btnCancel")
        self.btn_cancel.setEnabled(False)
        layout.addWidget(self.btn_open)
        layout.addWidget(self.btn_cancel)
        layout.addStretch(1)
        self.btn_convert = QPushButton("转换成 PDF")
        self.btn_convert.setObjectName("btnConvert")
        self.btn_merge = QPushButton("一键合并")
        self.btn_merge.setObjectName("btnMerge")
        layout.addWidget(self.btn_convert)
        layout.addWidget(self.btn_merge)
        self.btn_open.clicked.connect(self._open_output)
        self.btn_cancel.clicked.connect(self._request_cancel)
        self.btn_convert.clicked.connect(lambda: self.start_batch(False))
        self.btn_merge.clicked.connect(lambda: self.start_batch(True))
        return bar

    def add_paths(self, paths: list[str]) -> None:
        files, notes = collect_files([Path(path) for path in paths])
        for note in notes:
            self._append_log(note)
        known: set[Path] = set()
        for job in self.jobs:
            try:
                known.add(job.path.resolve())
            except OSError:
                known.add(job.path)
        fresh: list[tuple[str, str]] = []
        new_jobs: list[UiJob] = []
        for path in files:
            try:
                key = path.resolve()
            except OSError:
                key = path
            if key in known:
                self._append_log(f"已在列表中：{path.name}")
                continue
            known.add(key)
            kind = kind_of(path) or ""
            job = UiJob(
                job_id=uuid.uuid4().hex[:10],
                path=path,
                kind=kind,
                scanned=kind != "excel",
                status="等待" if kind != "excel" else "读取中",
            )
            new_jobs.append(job)
            if kind == "excel":
                fresh.append((job.job_id, str(path)))
        if new_jobs:
            new_jobs = self._order_jobs(new_jobs)
            if any(job.kind == "image" for job in new_jobs):
                self._append_log(f"新加入的图片按名称{self._order_word()}排列。")
            self.jobs.extend(new_jobs)
        self._rebuild()
        if fresh:
            self._start_scan(fresh)

    def start_batch(self, merge: bool) -> None:
        if self._busy:
            return
        chosen = [job for job in self.jobs if job.included]
        if not chosen:
            QMessageBox.information(self, APP_NAME, "请先勾选要处理的文件。")
            return
        output_dir: Path | None
        if self.radio_folder.isChecked():
            text = self.edit_output.text().strip()
            if not text:
                QMessageBox.information(self, APP_NAME, "请选择输出目录。")
                return
            output_dir = Path(text)
        else:
            output_dir = None
        options = Options(
            output_dir=output_dir,
            paper=self.combo_paper.currentText() or "A4",
            orientation=str(self.combo_orientation.currentData() or "auto"),
            fit_one_page=self.check_fit_one.isChecked(),
            overwrite=self.check_overwrite.isChecked(),
            merge=merge,
            merge_name=self.edit_merge.text().strip() or "合并文档.pdf",
        )
        specs = [self._spec_for(job) for job in chosen]
        self._cancel = threading.Event()
        self._set_busy(True)
        self.progress.setRange(0, max(1, len(specs)))
        self.progress.setValue(0)
        action = "一键合并" if merge else "转换成 PDF"
        self._append_log(action)
        self._set_status("正在处理…")
        worker = BatchWorker(specs, options, self._cancel)
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self._append_log)
        worker.file_status.connect(self._on_file_status)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_batch_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        self._thread = thread
        self._batch_worker = worker
        thread.start()

    def wait_until_idle(self, timeout_ms: int = 3000) -> None:
        from PySide6.QtWidgets import QApplication

        app = QApplication.instance()
        for _ in range(max(1, timeout_ms // 20)):
            if app is not None:
                app.processEvents()
            if not self._busy and (self._scan_thread is None or not self._scan_thread.isRunning()):
                scanning = any(job.kind == "excel" and not job.scanned for job in self.jobs)
                if not scanning:
                    return
            QThread.msleep(20)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.add_paths(paths)
            event.acceptProposedAction()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._busy:
            QMessageBox.information(self, APP_NAME, "正在转换。可先点停止，等当前文件结束后再关闭。")
            event.ignore()
            return
        if self._scan_thread is not None and self._scan_thread.isRunning():
            self._scan_thread.wait(3000)
        self._save_window_settings()
        event.accept()

    def _pick_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "添加文件", self._browse_start(), FILE_FILTER)
        if paths:
            self.add_paths(paths)

    def _pick_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "添加文件夹", self._browse_start())
        if path:
            self.add_paths([path])

    def _browse_output(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "输出目录", self.edit_output.text().strip() or self._browse_start())
        if path:
            self.edit_output.setText(path)
            self.radio_folder.setChecked(True)

    def _browse_start(self) -> str:
        text = self.edit_output.text().strip()
        if text and Path(text).exists():
            return text
        if self.jobs:
            return str(self.jobs[0].path.parent)
        return str(Path.home())

    def _edit_sheets(self) -> None:
        job = self._current_excel_job()
        if job is None:
            QMessageBox.information(self, APP_NAME, "请先选中一个 Excel 文件。")
            return
        if not job.scanned:
            QMessageBox.information(self, APP_NAME, "工作表还在读取，请稍候。")
            return
        self._open_sheet_dialog(job)

    def _open_sheet_dialog(self, job: UiJob) -> None:
        dialog = SheetDialog(self, job.path.name, job.sheets, job.selected, job.path)
        if dialog.exec() != SheetDialog.DialogCode.Accepted:
            return
        job.sheets = dialog.sheets
        job.scanned = True
        job.selected = dialog.selected_names()
        self._update_job_row(job)

    def _current_excel_job(self) -> UiJob | None:
        rows = self._selected_rows()
        if len(rows) != 1:
            return None
        job = self.jobs[rows[0]]
        if job.kind != "excel":
            return None
        return job

    def _remove_selected(self) -> None:
        rows = set(self._selected_rows())
        if not rows:
            return
        self.jobs = [job for index, job in enumerate(self.jobs) if index not in rows]
        self._rebuild()

    def _clear_jobs(self) -> None:
        self.jobs.clear()
        self._rebuild()

    def _move_selected(self, delta: int) -> None:
        rows = self._selected_rows()
        if len(rows) != 1:
            return
        index = rows[0]
        target = index + delta
        if target < 0 or target >= len(self.jobs):
            return
        self.jobs[index], self.jobs[target] = self.jobs[target], self.jobs[index]
        self._rebuild()
        self._select_rows([target])

    def _apply_row_move(self, selected: list[int], insert_at: int) -> None:
        if self._busy:
            return
        updated, new_rows = reorder_rows(self.jobs, list(selected), insert_at)
        if [job.job_id for job in updated] == [job.job_id for job in self.jobs]:
            return
        scroll = self.table.verticalScrollBar().value()
        self.jobs = updated
        self._rebuild()
        self.table.verticalScrollBar().setValue(scroll)
        self._select_rows(new_rows)

    def _select_rows(self, rows: list[int]) -> None:
        selection = self.table.selectionModel()
        model = self.table.model()
        if selection is None or model is None:
            return
        picked = QItemSelection()
        first = None
        last_column = max(0, self.table.columnCount() - 1)
        for row in rows:
            if row < 0 or row >= self.table.rowCount():
                continue
            start = model.index(row, 0)
            picked.select(start, model.index(row, last_column))
            if first is None:
                first = start
        if first is None:
            selection.clearSelection()
            return
        selection.select(picked, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        selection.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.table.scrollTo(first)

    def _selected_rows(self) -> list[int]:
        return sorted({item.row() for item in self.table.selectedIndexes()})

    def _start_scan(self, items: list[tuple[str, str]]) -> None:
        worker = ScanWorker(items)
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.ready.connect(self._on_sheets_ready)
        worker.done.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        self._scan_thread = thread
        self._scan_worker = worker
        thread.start()

    def _on_sheets_ready(self, job_id: str, payload: object) -> None:
        job = self._job_by_id(job_id)
        if job is None:
            return
        if isinstance(payload, Exception):
            job.scanned = True
            job.selected = None
            job.status = "读取失败"
            self._append_log(f"{job.path.name} 的工作表没有读出来：{payload}")
        else:
            sheets = list(payload)
            job.sheets = sheets
            job.scanned = True
            job.selected = default_selection(sheets)
            if job.status == "读取中":
                job.status = "等待"
        self._update_job_row(job)

    def _on_file_status(self, job_id: str, status: str, message: str) -> None:
        job = self._job_by_id(job_id)
        if job is None:
            return
        job.status = message if status == "完成" else status
        if status == "失败":
            job.status = "失败"
        self._update_job_row(job)

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(done)

    def _on_batch_finished(self, result: object) -> None:
        self._set_busy(False)
        ok_count = getattr(result, "ok_count", 0)
        fail_count = getattr(result, "fail_count", 0)
        merged = getattr(result, "merged", None)
        cancelled = getattr(result, "cancelled", False)
        if merged is not None:
            self._last_folder = Path(merged).parent
            self.btn_open.setEnabled(True)
        else:
            for item in getattr(result, "files", []):
                output = getattr(item, "output", None)
                if output:
                    self._last_folder = Path(output).parent
                    self.btn_open.setEnabled(True)
                    break
        if cancelled:
            text = f"已停止。完成 {ok_count} 个，失败 {fail_count} 个。"
        else:
            text = f"完成 {ok_count} 个，失败 {fail_count} 个。"
        if merged is not None:
            text += f" 合并文件：{merged.name}"
        self._set_status(text)
        if fail_count and not ok_count and not cancelled:
            QMessageBox.warning(self, APP_NAME, "这次没有成功生成 PDF。请看下方记录。")

    def _request_cancel(self) -> None:
        self._cancel.set()
        self._set_status("正在停止，当前文件结束后不再继续。")

    def _open_output(self) -> None:
        if self._last_folder and self._last_folder.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._last_folder)))

    def _rebuild(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.jobs))
        for row, job in enumerate(self.jobs):
            self._write_row(row, job)
        self.table.blockSignals(False)
        self._sync_empty()

    def _write_row(self, row: int, job: UiJob) -> None:
        check = QTableWidgetItem("")
        check.setFlags(_ROW_FLAGS | Qt.ItemFlag.ItemIsUserCheckable)
        check.setCheckState(Qt.CheckState.Checked if job.included else Qt.CheckState.Unchecked)
        check.setData(Qt.ItemDataRole.UserRole, job.job_id)
        name = QTableWidgetItem(job.path.name)
        name.setFlags(_ROW_FLAGS)
        name.setToolTip(str(job.path))
        name.setData(Qt.ItemDataRole.UserRole, job.job_id)
        kind = QTableWidgetItem(kind_label(job.kind))
        kind.setFlags(_ROW_FLAGS)
        scope = QTableWidgetItem(self._scope_text(job))
        scope.setFlags(_ROW_FLAGS)
        scope.setToolTip(self._scope_text(job))
        status = QTableWidgetItem(job.status)
        status.setFlags(_ROW_FLAGS)
        status.setToolTip(job.status)
        for column, item in enumerate((check, name, kind, scope, status)):
            self.table.setItem(row, column, item)

    def _update_job_row(self, job: UiJob) -> None:
        for row, current in enumerate(self.jobs):
            if current.job_id == job.job_id:
                self.table.blockSignals(True)
                self._write_row(row, job)
                self.table.blockSignals(False)
                return

    def _spec_for(self, job: UiJob) -> JobSpec:
        selected: list[str] | None = None
        if job.kind == "excel" and job.scanned and job.sheets:
            selected = list(job.selected or [])
        return JobSpec(job.job_id, job.path, job.kind, selected)

    def _scope_text(self, job: UiJob) -> str:
        if job.kind == "excel":
            if not job.scanned:
                return "正在读取工作表"
            return sheet_summary(job.sheets, job.selected)
        if job.kind == "image":
            return "按纸张容纳，不超出页面"
        if job.kind == "pdf":
            return "直接参与合并或复制"
        return "整篇文档"

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if item.column() != 0:
            return
        job_id = item.data(Qt.ItemDataRole.UserRole)
        job = self._job_by_id(str(job_id or ""))
        if job is None:
            return
        job.included = item.checkState() == Qt.CheckState.Checked

    def _on_double_click(self, item: QTableWidgetItem) -> None:
        job = self.jobs[item.row()]
        if job.kind == "excel" and job.scanned:
            self._open_sheet_dialog(job)

    def _job_by_id(self, job_id: str) -> UiJob | None:
        for job in self.jobs:
            if job.job_id == job_id:
                return job
        return None

    def _image_descending(self) -> bool:
        return self.combo_name_order.currentData() == "desc"

    def _order_word(self) -> str:
        return "递减" if self._image_descending() else "递增"

    def _order_jobs(self, jobs: list[UiJob]) -> list[UiJob]:
        return arrange_by_image_name(
            jobs,
            lambda job: job.kind,
            lambda job: job.path.name,
            descending=self._image_descending(),
        )

    def _on_name_order_changed(self) -> None:
        if not any(job.kind == "image" for job in self.jobs):
            return
        self.jobs = self._order_jobs(self.jobs)
        self._rebuild()
        self._append_log(f"图片已按名称{self._order_word()}排列。")

    def _sync_empty(self) -> None:
        has_rows = bool(self.jobs)
        self.empty.setVisible(not has_rows)
        self.table.setVisible(has_rows)

    def _sync_output_enabled(self) -> None:
        enabled = self.radio_folder.isChecked() and not self._busy
        self.edit_output.setEnabled(enabled)
        self.btn_browse.setEnabled(not self._busy)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for button in (
            self.btn_add_files,
            self.btn_add_folder,
            self.btn_sheets,
            self.btn_remove,
            self.btn_clear,
            self.btn_up,
            self.btn_down,
            self.btn_convert,
            self.btn_merge,
        ):
            button.setEnabled(not busy)
        self.btn_cancel.setEnabled(busy)
        self.table.setEnabled(not busy)
        self.combo_name_order.setEnabled(not busy)
        self.combo_paper.setEnabled(not busy)
        self.combo_orientation.setEnabled(not busy)
        self.check_fit_one.setEnabled(not busy)
        self.check_overwrite.setEnabled(not busy)
        self.edit_merge.setEnabled(not busy)
        self.radio_beside.setEnabled(not busy)
        self.radio_folder.setEnabled(not busy)
        self._sync_output_enabled()

    def _append_log(self, text: str) -> None:
        self.log.appendPlainText(text)

    def _set_status(self, text: str) -> None:
        self.statusBar().showMessage(text)

    def _mark_persist_ready(self) -> None:
        self._persist_ready = True

    def _restore_geometry(self) -> None:
        state = self.settings.get("window_state") or {}
        if state.get("maximized"):
            self.showMaximized()
            return
        screen = self.screen().availableGeometry() if self.screen() else None
        geo = dict(state.get("normal_geometry") or {})
        if screen is not None:
            geo = clamp_geometry(geo, screen)
        self.setGeometry(int(geo["x"]), int(geo["y"]), int(geo["width"]), int(geo["height"]))

    def _save_window_settings(self) -> None:
        if not self._persist_ready:
            return
        self.settings["output_mode"] = "folder" if self.radio_folder.isChecked() else "beside"
        self.settings["output_dir"] = self.edit_output.text().strip()
        self.settings["paper"] = self.combo_paper.currentText()
        self.settings["orientation"] = self.combo_orientation.currentData()
        self.settings["fit_one_page"] = self.check_fit_one.isChecked()
        self.settings["overwrite"] = self.check_overwrite.isChecked()
        self.settings["merge_name"] = self.edit_merge.text().strip() or "合并文档.pdf"
        self.settings["name_order"] = str(self.combo_name_order.currentData() or "asc")
        normal = self.normalGeometry()
        self.settings["window_state"] = {
            "maximized": self.isMaximized(),
            "normal_geometry": {
                "x": int(normal.x()),
                "y": int(normal.y()),
                "width": int(normal.width()),
                "height": int(normal.height()),
            },
        }
        save_settings(self.settings)
