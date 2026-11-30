from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QDragEnterEvent, QDropEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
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
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, __version__
from app.engine.models import FieldBinding, MergeOptions, SheetRef
from app.engine.scan import iter_excel_files, list_sheets
from app.engine.write import default_output_path
from app.paths import icon_path, logo_path
from app.settings import clamp_geometry, load_settings, save_settings
from app.ui.styles import APP_QSS
from app.ui.workers import EngineWorker


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("mainWindow")
        self.setAccessibleName(APP_NAME)
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(1020, 680)
        self.setStyleSheet(APP_QSS)
        self.setAcceptDrops(True)
        ico = icon_path()
        if ico.exists():
            self.setWindowIcon(QIcon(str(ico)))

        self.settings = load_settings()
        self.scans: dict[str, object] = {}
        self._busy = False
        self._pending_action: str | None = None
        self._persist_ready = False
        self._thread: QThread | None = None
        self._worker: EngineWorker | None = None

        self._build()
        self._restore_geometry()
        self._append_log("就绪。把 Excel 拖进来，或点左侧添加文件。")
        QTimer.singleShot(0, self._mark_persist_ready)

    def _build(self) -> None:
        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 12)
        root.setSpacing(12)
        root.addWidget(self._build_header())

        splitter = QSplitter(Qt.Orientation.Vertical)
        top = QSplitter(Qt.Orientation.Horizontal)
        top.addWidget(self._build_source_card())
        top.addWidget(self._build_field_card())
        top.setStretchFactor(0, 5)
        top.setStretchFactor(1, 7)
        splitter.addWidget(top)
        splitter.addWidget(self._build_bottom())
        splitter.setStretchFactor(0, 7)
        splitter.setStretchFactor(1, 4)
        root.addWidget(splitter, 1)
        root.addWidget(self._build_footer())

        status = QStatusBar()
        self.progress = QProgressBar()
        self.progress.setFixedWidth(160)
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        status.addPermanentWidget(self.progress)
        self.setStatusBar(status)
        self._set_status("把不同工作簿里的表勾上，再按字段合并。")

    def _build_header(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("headerBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(14, 10, 16, 10)
        layout.setSpacing(12)

        logo = QLabel()
        logo.setObjectName("logoLabel")
        pix = QPixmap(str(logo_path()))
        if not pix.isNull():
            logo.setPixmap(
                pix.scaled(
                    64,
                    64,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        logo.setFixedSize(64, 64)
        logo.setScaledContents(False)
        layout.addWidget(logo)

        titles = QVBoxLayout()
        titles.setSpacing(2)
        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        sub = QLabel("不同工作簿、不同工作表，勾选字段后对齐合并。结果另存，不改原件。")
        sub.setObjectName("appSubtitle")
        titles.addWidget(title)
        titles.addWidget(sub)
        layout.addLayout(titles, 1)

        self.summary_label = QLabel("未选择工作表")
        self.summary_label.setObjectName("muted")
        layout.addWidget(self.summary_label, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _card(self, title: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 10, 12, 12)
        box.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("cardTitle")
        box.addWidget(label)
        return card, box

    def _build_source_card(self) -> QFrame:
        card, box = self._card("1. 工作簿与工作表")
        buttons = QHBoxLayout()
        self.btn_add_files = QPushButton("添加文件")
        self.btn_add_files.setObjectName("btnAddFiles")
        self.btn_add_folder = QPushButton("添加文件夹")
        self.btn_add_folder.setObjectName("btnAddFolder")
        self.btn_remove = QPushButton("移除")
        self.btn_clear = QPushButton("清空")
        for button in (self.btn_add_files, self.btn_add_folder, self.btn_remove, self.btn_clear):
            buttons.addWidget(button)
        buttons.addStretch(1)
        box.addLayout(buttons)

        self.tree = QTreeWidget()
        self.tree.setObjectName("treeSources")
        self.tree.setHeaderLabels(["来源", "工作表", "行数"])
        self.tree.setColumnWidth(0, 200)
        self.tree.setColumnWidth(1, 120)
        self.tree.header().setStretchLastSection(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.itemChanged.connect(self._on_tree_changed)
        box.addWidget(self.tree, 1)

        options = QHBoxLayout()
        options.addWidget(QLabel("表头行"))
        self.header_spin = QSpinBox()
        self.header_spin.setObjectName("spinHeaderRow")
        self.header_spin.setRange(1, 50)
        self.header_spin.setValue(int(self.settings.get("header_row") or 1))
        options.addWidget(self.header_spin)
        self.auto_header = QCheckBox("自动识别表头")
        self.auto_header.setChecked(bool(self.settings.get("auto_header")))
        options.addWidget(self.auto_header)
        options.addStretch(1)
        self.btn_scan = QPushButton("识别字段")
        self.btn_scan.setObjectName("btnScanFields")
        options.addWidget(self.btn_scan)
        box.addLayout(options)

        self.btn_add_files.clicked.connect(self._add_files)
        self.btn_add_folder.clicked.connect(self._add_folder)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._clear_sources)
        self.btn_scan.clicked.connect(self._scan_selected)
        return card

    def _build_field_card(self) -> QFrame:
        card, box = self._card("2. 选择按字段合并")
        mode_row = QHBoxLayout()
        self.radio_stack = QRadioButton("纵向追加（字段对齐）")
        self.radio_stack.setObjectName("radioStack")
        self.radio_join = QRadioButton("横向关联（关键字段）")
        self.radio_join.setObjectName("radioJoin")
        if self.settings.get("mode") == "join":
            self.radio_join.setChecked(True)
        else:
            self.radio_stack.setChecked(True)
        mode_row.addWidget(self.radio_stack)
        mode_row.addWidget(self.radio_join)
        mode_row.addWidget(QLabel("关联方式"))
        self.join_how = QComboBox()
        self.join_how.addItems(["left 以左侧为准", "inner 只保留共有", "outer 全部保留"])
        how = str(self.settings.get("join_how") or "left")
        mapping = {"left": 0, "inner": 1, "outer": 2}
        self.join_how.setCurrentIndex(mapping.get(how, 0))
        mode_row.addWidget(self.join_how)
        mode_row.addStretch(1)
        box.addLayout(mode_row)

        flags = QHBoxLayout()
        self.chk_source_file = QCheckBox("来源文件名")
        self.chk_source_sheet = QCheckBox("来源工作表")
        self.chk_skip_empty = QCheckBox("跳过空行")
        self.chk_dedupe = QCheckBox("去掉完全重复行")
        self.chk_source_file.setChecked(bool(self.settings.get("add_source_file", True)))
        self.chk_source_sheet.setChecked(bool(self.settings.get("add_source_sheet", True)))
        self.chk_skip_empty.setChecked(bool(self.settings.get("skip_empty_rows", True)))
        self.chk_dedupe.setChecked(bool(self.settings.get("drop_duplicates", False)))
        for box_item in (self.chk_source_file, self.chk_source_sheet, self.chk_skip_empty, self.chk_dedupe):
            flags.addWidget(box_item)
        flags.addStretch(1)
        box.addLayout(flags)

        hint = QLabel("勾选要保留的字段。横向关联时，再勾选关键字段（如商品、单号、客户）。同义列名会自动对齐，可在表里改。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        box.addWidget(hint)

        self.field_table = QTableWidget(0, 3)
        self.field_table.setObjectName("tableFields")
        self.field_table.setHorizontalHeaderLabels(["启用", "输出字段", "关键字段"])
        self.field_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.field_table.verticalHeader().setVisible(False)
        self.field_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        box.addWidget(self.field_table, 1)
        return card

    def _build_bottom(self) -> QFrame:
        card, box = self._card("3. 预览与日志")
        tabs = QTabWidget()
        tabs.setObjectName("bottomTabs")
        self.preview = QTableWidget()
        self.preview.setObjectName("tablePreview")
        self.preview.verticalHeader().setVisible(False)
        self.log = QPlainTextEdit()
        self.log.setObjectName("textLog")
        self.log.setReadOnly(True)
        tabs.addTab(self.preview, "预览")
        tabs.addTab(self.log, "日志")
        box.addWidget(tabs, 1)
        return card

    def _build_footer(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("footerBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.addWidget(QLabel("输出到"))
        self.output_edit = QLineEdit()
        self.output_edit.setObjectName("editOutput")
        self.output_edit.setPlaceholderText("选择一个新的 xlsx 文件，不会覆盖原表")
        layout.addWidget(self.output_edit, 1)
        browse = QPushButton("浏览")
        browse.setObjectName("btnBrowseOutput")
        browse.clicked.connect(self._browse_output)
        layout.addWidget(browse)
        self.btn_preview = QPushButton("预览合并")
        self.btn_preview.setObjectName("btnPreview")
        self.btn_merge = QPushButton("开始合并")
        self.btn_merge.setObjectName("primaryButton")
        self.btn_merge.setAccessibleName("开始合并")
        self.btn_preview.clicked.connect(self._preview)
        self.btn_merge.clicked.connect(self._merge)
        layout.addWidget(self.btn_preview)
        layout.addWidget(self.btn_merge)
        return bar

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.toLocalFile()]
        self._ingest_paths(paths)

    def _ingest_paths(self, paths: list[Path]) -> None:
        files: list[Path] = []
        for path in paths:
            if path.is_dir():
                files.extend(iter_excel_files(path, recursive=True))
            elif path.is_file():
                files.append(path)
        added = 0
        for file in files:
            added += self._add_workbook(file)
        if added:
            self._append_log(f"已加入 {added} 个工作表。")
            self._scan_selected()
        self._refresh_summary()

    def _add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "选择 Excel 工作簿",
            "",
            "Excel 与 CSV (*.xlsx *.xlsm *.csv);;全部文件 (*.*)",
        )
        if files:
            self._ingest_paths([Path(item) for item in files])

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if folder:
            self._ingest_paths([Path(folder)])

    def _add_workbook(self, path: Path) -> int:
        path = path.resolve()
        existing = self._file_item(path)
        if existing:
            return 0
        try:
            sheets = list_sheets(path)
        except Exception as exc:  # noqa: BLE001
            self._append_log(f"跳过 {path.name}：{exc}")
            return 0
        self.tree.blockSignals(True)
        file_item = QTreeWidgetItem([path.name, f"{len(sheets)} 张表", ""])
        file_item.setData(0, Qt.ItemDataRole.UserRole, str(path))
        file_item.setFlags(file_item.flags() | Qt.ItemFlag.ItemIsAutoTristate | Qt.ItemFlag.ItemIsUserCheckable)
        file_item.setCheckState(0, Qt.CheckState.Checked)
        file_item.setToolTip(0, str(path))
        for sheet in sheets:
            child = QTreeWidgetItem([path.name, sheet, ""])
            child.setData(0, Qt.ItemDataRole.UserRole, str(path))
            child.setData(1, Qt.ItemDataRole.UserRole, sheet)
            child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            child.setCheckState(0, Qt.CheckState.Checked)
            file_item.addChild(child)
        self.tree.addTopLevelItem(file_item)
        file_item.setExpanded(True)
        self.tree.blockSignals(False)
        return len(sheets)

    def _file_item(self, path: Path) -> QTreeWidgetItem | None:
        target = str(path.resolve())
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if item and item.data(0, Qt.ItemDataRole.UserRole) == target:
                return item
        return None

    def _remove_selected(self) -> None:
        for item in self.tree.selectedItems():
            parent = item.parent()
            if parent is None:
                index = self.tree.indexOfTopLevelItem(item)
                self.tree.takeTopLevelItem(index)
            else:
                parent.removeChild(item)
        self._refresh_summary()

    def _clear_sources(self) -> None:
        self.tree.clear()
        self.scans.clear()
        self.field_table.setRowCount(0)
        self.preview.setRowCount(0)
        self.preview.setColumnCount(0)
        self._refresh_summary()

    def _selected_refs(self) -> list[SheetRef]:
        refs: list[SheetRef] = []
        header_row = int(self.header_spin.value())
        for index in range(self.tree.topLevelItemCount()):
            file_item = self.tree.topLevelItem(index)
            if file_item is None:
                continue
            for child_index in range(file_item.childCount()):
                child = file_item.child(child_index)
                if child.checkState(0) != Qt.CheckState.Checked:
                    continue
                path = Path(str(child.data(0, Qt.ItemDataRole.UserRole)))
                sheet = str(child.data(1, Qt.ItemDataRole.UserRole))
                refs.append(SheetRef(path=path, sheet_name=sheet, header_row=header_row))
        return refs

    def _on_tree_changed(self, _item: QTreeWidgetItem, _column: int) -> None:
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        refs = self._selected_refs()
        files = {ref.path for ref in refs}
        self.summary_label.setText(f"{len(files)} 个工作簿 · {len(refs)} 张工作表")
        if refs and not self.output_edit.text().strip():
            directory = self.settings.get("last_output_dir") or None
            self.output_edit.setText(str(default_output_path(refs[0].path, Path(directory) if directory else None)))

    def _scan_selected(self) -> None:
        refs = self._selected_refs()
        if not refs:
            QMessageBox.information(self, APP_NAME, "请先勾选至少一张工作表。")
            return
        self._run_worker("scan", refs, bool(self.auto_header.isChecked()))

    def _current_bindings(self) -> list[FieldBinding]:
        bindings: list[FieldBinding] = []
        source_keys: list[str] = []
        for index in range(3, self.field_table.columnCount()):
            header = self.field_table.horizontalHeaderItem(index)
            source_keys.append(str(header.data(Qt.ItemDataRole.UserRole) or "") if header else "")
        for row in range(self.field_table.rowCount()):
            enabled_item = self.field_table.item(row, 0)
            name_item = self.field_table.item(row, 1)
            key_item = self.field_table.item(row, 2)
            if name_item is None:
                continue
            sources: dict[str, str] = {}
            for offset, key in enumerate(source_keys):
                combo = self.field_table.cellWidget(row, 3 + offset)
                if isinstance(combo, QComboBox) and key:
                    text = combo.currentText()
                    sources[str(key)] = "" if text in {"", "（不映射）"} else text
            bindings.append(
                FieldBinding(
                    output_name=name_item.text().strip() or f"字段{row + 1}",
                    enabled=enabled_item.checkState() == Qt.CheckState.Checked if enabled_item else False,
                    is_key=key_item.checkState() == Qt.CheckState.Checked if key_item else False,
                    sources=sources,
                )
            )
        return bindings

    def _options(self) -> MergeOptions:
        how = ["left", "inner", "outer"][self.join_how.currentIndex()]
        return MergeOptions(
            mode="join" if self.radio_join.isChecked() else "stack",
            join_how=how,  # type: ignore[arg-type]
            skip_empty_rows=self.chk_skip_empty.isChecked(),
            add_source_file=self.chk_source_file.isChecked(),
            add_source_sheet=self.chk_source_sheet.isChecked(),
            drop_duplicates=self.chk_dedupe.isChecked(),
        )

    def _ordered_scans(self):
        refs = self._selected_refs()
        result = []
        for ref in refs:
            scan = self.scans.get(ref.key)
            if scan is None:
                raise ValueError(f"尚未识别字段：{ref.label}。请先点“识别字段”。")
            result.append(scan)
        return result

    def _preview(self) -> None:
        self._start_job("preview")

    def _merge(self) -> None:
        self._start_job("merge")

    def _start_job(self, action: str) -> None:
        try:
            if self._busy:
                self._set_status("正在处理，请稍候…")
                self._append_log("正在处理上一项任务，请稍候再点。")
                return
            refs = self._selected_refs()
            if not refs:
                self._alert("请先勾选至少一张工作表。")
                return
            if action == "merge":
                output_text = self.output_edit.text().strip()
                if not output_text:
                    directory = self.settings.get("last_output_dir") or None
                    self.output_edit.setText(str(default_output_path(refs[0].path, Path(directory) if directory else None)))
                    output_text = self.output_edit.text().strip()
                output = Path(output_text)
                if output.suffix.lower() != ".xlsx":
                    output = output.with_suffix(".xlsx")
                    self.output_edit.setText(str(output))
            if any(ref.key not in self.scans for ref in refs) or self.field_table.rowCount() == 0:
                self._append_log("尚未识别字段，先识别再合并。")
                self._pending_action = action
                self._scan_selected()
                return
            scans = self._ordered_scans()
            bindings = self._current_bindings()
            if not any(item.enabled for item in bindings):
                self._alert("请至少勾选一个要保留的字段。")
                return
            self._switch_log()
            if action == "preview":
                self._append_log("开始预览…")
                self._run_worker("preview", scans, bindings, self._options())
                return
            self._append_log(f"开始合并到：{self.output_edit.text().strip()}")
            self._run_worker("merge", scans, bindings, self._options(), Path(self.output_edit.text().strip()))
        except Exception as exc:  # noqa: BLE001
            self._on_failed(str(exc))

    def _browse_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "保存合并结果", self.output_edit.text(), "Excel 工作簿 (*.xlsx)")
        if path:
            self.output_edit.setText(path)

    def _alert(self, message: str) -> None:
        self._append_log(message)
        self._set_status(message)
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Information)
        box.setText(message)
        box.setStyleSheet("QMessageBox { background: #FFFFFF; color: #15231C; } QLabel { color: #15231C; }")
        box.exec()

    def _switch_log(self) -> None:
        tabs = self.findChild(QTabWidget, "bottomTabs")
        if tabs is not None:
            tabs.setCurrentIndex(1)

    def _run_worker(self, action: str, *args) -> None:
        if self._busy:
            self._set_status("正在处理，请稍候…")
            return
        self._set_busy(True)
        thread = QThread(self)
        worker = EngineWorker()
        worker.moveToThread(thread)
        worker.scanned.connect(self._on_scanned)
        worker.previewed.connect(self._on_previewed)
        worker.merged.connect(self._on_merged)
        worker.failed.connect(self._on_failed)
        worker.status.connect(self._set_status)
        if action == "scan":
            thread.started.connect(lambda: worker.scan(*args))
        elif action == "preview":
            thread.started.connect(lambda: worker.preview(*args))
        else:
            thread.started.connect(lambda: worker.merge(*args))
        worker.scanned.connect(thread.quit)
        worker.previewed.connect(thread.quit)
        worker.merged.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(lambda: self._set_busy(False))
        self._thread = thread
        self._worker = worker
        thread.start()

    def _on_scanned(self, scans, bindings) -> None:
        self.scans = {scan.key: scan for scan in scans}
        errors = [scan for scan in scans if scan.error]
        for scan in scans:
            self._update_tree_rows(scan)
            if scan.error:
                self._append_log(f"失败 {scan.label}：{scan.error}")
            else:
                self._append_log(f"已识别 {scan.label}：{len(scan.headers)} 个字段，{scan.data_rows} 行。")
        self._fill_bindings(scans, bindings)
        self._set_status(f"已识别 {len(scans) - len(errors)} 张表。")
        if errors:
            self._pending_action = None

    def _update_tree_rows(self, scan) -> None:
        for index in range(self.tree.topLevelItemCount()):
            file_item = self.tree.topLevelItem(index)
            if file_item is None:
                continue
            for child_index in range(file_item.childCount()):
                child = file_item.child(child_index)
                path = str(child.data(0, Qt.ItemDataRole.UserRole))
                sheet = str(child.data(1, Qt.ItemDataRole.UserRole))
                if path == str(scan.ref.path.resolve()) and sheet == scan.ref.sheet_name:
                    child.setText(2, "错误" if scan.error else str(scan.data_rows))

    def _fill_bindings(self, scans, bindings: list[FieldBinding]) -> None:
        usable = [scan for scan in scans if not scan.error]
        self.field_table.clear()
        headers = ["启用", "输出字段", "关键字段"] + [scan.label for scan in usable]
        self.field_table.setColumnCount(len(headers))
        self.field_table.setHorizontalHeaderLabels(headers)
        for index, scan in enumerate(usable):
            item = self.field_table.horizontalHeaderItem(3 + index)
            item.setData(Qt.ItemDataRole.UserRole, scan.key)
            item.setToolTip(scan.label)
        self.field_table.setRowCount(len(bindings))
        for row, binding in enumerate(bindings):
            enabled = QTableWidgetItem()
            enabled.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            enabled.setCheckState(Qt.CheckState.Checked if binding.enabled else Qt.CheckState.Unchecked)
            name = QTableWidgetItem(binding.output_name)
            key = QTableWidgetItem()
            key.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            key.setCheckState(Qt.CheckState.Checked if binding.is_key else Qt.CheckState.Unchecked)
            self.field_table.setItem(row, 0, enabled)
            self.field_table.setItem(row, 1, name)
            self.field_table.setItem(row, 2, key)
            for offset, scan in enumerate(usable):
                combo = QComboBox()
                combo.addItem("（不映射）")
                combo.addItems(scan.headers)
                mapped = binding.sources.get(scan.key, "")
                if mapped:
                    index = combo.findText(mapped)
                    combo.setCurrentIndex(index if index >= 0 else 0)
                self.field_table.setCellWidget(row, 3 + offset, combo)
        self.field_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

    def _on_previewed(self, result) -> None:
        frame = result.frame.head(self._options().preview_rows)
        self.preview.setColumnCount(len(frame.columns))
        self.preview.setHorizontalHeaderLabels([str(column) for column in frame.columns])
        self.preview.setRowCount(len(frame))
        for row_index, row in enumerate(frame.astype(str).values.tolist()):
            for column_index, value in enumerate(row):
                self.preview.setItem(row_index, column_index, QTableWidgetItem("" if value == "nan" else str(value)))
        self.preview.resizeColumnsToContents()
        for warning in result.warnings + result.skipped:
            self._append_log(f"注意 {warning.source}：{warning.message}")
        self._append_log(f"预览 {min(len(frame), result.rows)} / {result.rows} 行，{len(result.columns)} 列。")
        self._set_status(f"预览完成，共 {result.rows} 行。")

    def _on_merged(self, result, path: str) -> None:
        self._on_previewed(result)
        self.output_edit.setText(path)
        self.settings["last_output_dir"] = str(Path(path).parent)
        self._append_log(f"已写出：{path}")
        self._set_status(f"合并完成：{result.rows} 行。")
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Information)
        box.setStyleSheet("QMessageBox { background: #FFFFFF; color: #15231C; } QLabel { color: #15231C; }")
        box.setText(f"已合并 {result.source_count} 张表，共 {result.rows} 行。")
        box.setInformativeText(path)
        open_button = box.addButton("打开文件", QMessageBox.ButtonRole.AcceptRole)
        folder_button = box.addButton("打开目录", QMessageBox.ButtonRole.ActionRole)
        box.addButton("关闭", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is open_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        elif clicked is folder_button:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    def _on_failed(self, message: str) -> None:
        self._append_log(f"失败：{message}")
        self._set_status("合并未完成。")
        box = QMessageBox(self)
        box.setWindowTitle(APP_NAME)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setStyleSheet("QMessageBox { background: #FFFFFF; color: #15231C; } QLabel { color: #15231C; }")
        box.setText(message)
        box.exec()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.progress.setRange(0, 0 if busy else 1)
        self.progress.setValue(0 if busy else 1)
        for widget in (
            self.btn_add_files,
            self.btn_add_folder,
            self.btn_scan,
            self.btn_preview,
            self.btn_merge,
        ):
            widget.setEnabled(not busy)
        if not busy and self._pending_action in {"preview", "merge"}:
            pending = self._pending_action
            self._pending_action = None
            QTimer.singleShot(0, lambda action=pending: self._start_job(action))

    def _append_log(self, text: str) -> None:
        self.log.appendPlainText(text)

    def _set_status(self, text: str) -> None:
        self.statusBar().showMessage(text)

    def _restore_geometry(self) -> None:
        screen = self.screen() or self.windowHandle().screen() if self.windowHandle() else None
        available = screen.availableGeometry() if screen else self.rect()
        geo = clamp_geometry((self.settings.get("window_state") or {}).get("normal_geometry") or {}, available)
        self.setGeometry(geo["x"], geo["y"], geo["width"], geo["height"])
        if (self.settings.get("window_state") or {}).get("maximized"):
            self.showMaximized()

    def _capture_geometry(self) -> None:
        if not self._persist_ready or self.isMinimized() or not self.isVisible():
            return
        state = self.settings.setdefault("window_state", {})
        if self.isMaximized():
            state["maximized"] = True
            return
        rect = self.geometry()
        state["normal_geometry"] = {"x": rect.x(), "y": rect.y(), "width": rect.width(), "height": rect.height()}
        state["maximized"] = False

    def _mark_persist_ready(self) -> None:
        self._persist_ready = True

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._capture_geometry()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._capture_geometry()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._capture_geometry()
        self.settings.update(
            {
                "header_row": int(self.header_spin.value()),
                "auto_header": self.auto_header.isChecked(),
                "mode": "join" if self.radio_join.isChecked() else "stack",
                "join_how": ["left", "inner", "outer"][self.join_how.currentIndex()],
                "skip_empty_rows": self.chk_skip_empty.isChecked(),
                "add_source_file": self.chk_source_file.isChecked(),
                "add_source_sheet": self.chk_source_sheet.isChecked(),
                "drop_duplicates": self.chk_dedupe.isChecked(),
            }
        )
        save_settings(self.settings)
        super().closeEvent(event)
