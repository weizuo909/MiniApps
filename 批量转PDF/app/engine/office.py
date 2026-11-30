from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from .merge_pdf import merge_pdfs, page_count
from .models import (
    PAPER_CODE,
    OPENPYXL_EXTS,
    Options,
    SheetInfo,
    choose_orientation,
)
from .sheets import list_sheets, resolve_sheets

XL_PDF = 0
XL_VISIBLE = -1
WD_PDF = 17


class OfficeMissing(RuntimeError):
    pass


def engine_summary() -> str:
    found: list[str] = []
    if find_office_exe("EXCEL.EXE"):
        found.append("Microsoft Excel")
    if find_office_exe("WINWORD.EXE"):
        found.append("Microsoft Word")
    if find_soffice():
        found.append("LibreOffice")
    if not found:
        return "未检测到 Office。图片转 PDF 和 PDF 合并仍可使用。"
    return "可用引擎：" + "、".join(found)


def find_office_exe(name: str) -> Path | None:
    roots = (
        Path(r"C:\Program Files\Microsoft Office\root\Office16"),
        Path(r"C:\Program Files (x86)\Microsoft Office\root\Office16"),
        Path(r"C:\Program Files\Microsoft Office\Office16"),
        Path(r"C:\Program Files (x86)\Microsoft Office\Office16"),
    )
    for root in roots:
        candidate = root / name
        if candidate.exists():
            return candidate
    return None


def find_soffice() -> Path | None:
    candidates: list[Path] = []
    found = shutil.which("soffice")
    if found:
        candidates.append(Path(found))
    candidates.extend(
        (
            Path(r"C:\Program Files\LibreOffice\program\soffice.exe"),
            Path(r"C:\Program Files (x86)\LibreOffice\program\soffice.exe"),
        )
    )
    for candidate in candidates:
        if _is_libreoffice(candidate):
            return candidate
    return None


def _is_libreoffice(path: Path) -> bool:
    if path.suffix.lower() in {".cmd", ".bat"} or not path.exists():
        return False
    folder = path.parent
    return (folder / "soffice.bin").exists() or (folder / "version.ini").exists()


def _ensure_com() -> None:
    try:
        import pythoncom

        pythoncom.CoInitialize()
    except Exception:
        return


def short_error(exc: BaseException) -> str:
    text = str(exc).strip()
    lowered = text.lower()
    if "password" in lowered or "密码" in text:
        return "文件可能设有打开密码，无法转换。"
    if "being used by" in lowered or "正在使用" in text:
        return "文件正在被其他程序占用。"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1][:400] if lines else "转换失败。"


class ExcelSession:
    def __init__(self) -> None:
        self.app = None
        self.pid: int | None = None
        self.progid = ""

    def start(self) -> None:
        if self.app is not None:
            return
        import win32com.client
        import win32process

        _ensure_com()
        errors: list[str] = []
        for progid in ("Excel.Application", "Ket.Application", "ET.Application"):
            try:
                app = win32com.client.DispatchEx(progid)
                self.app = app
                self.progid = progid
                break
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{progid}: {short_error(exc)}")
        if self.app is None:
            raise OfficeMissing("没有可用的 Excel。" + " ".join(errors))
        self.app.Visible = False
        self.app.DisplayAlerts = False
        self.app.AskToUpdateLinks = False
        try:
            self.app.AutomationSecurity = 3
            self.app.ScreenUpdating = False
            self.app.EnableEvents = False
        except Exception:
            pass
        try:
            hwnd = int(self.app.Hwnd)
            self.pid = int(win32process.GetWindowThreadProcessId(hwnd)[1])
        except Exception:
            self.pid = None

    def stop(self) -> None:
        app = self.app
        pid = self.pid
        self.app = None
        self.pid = None
        _release_office_app(app, pid)

    def list_sheets(self, source: Path) -> list[SheetInfo]:
        self.start()
        work = Path(tempfile.mkdtemp(prefix="batchpdf_list_"))
        book = None
        try:
            local = work / f"book{source.suffix.lower()}"
            shutil.copyfile(source, local)
            book = self.app.Workbooks.Open(
                str(local),
                UpdateLinks=0,
                ReadOnly=True,
                IgnoreReadOnlyRecommended=True,
                AddToMru=False,
            )
            sheets: list[SheetInfo] = []
            for sheet in list(book.Sheets):
                visible = int(sheet.Visible)
                state = {-1: "visible", 0: "hidden", 2: "veryHidden"}.get(visible, "visible")
                rows, cols, area = _com_bounds(sheet)
                sheets.append(SheetInfo(str(sheet.Name), state, rows, cols, area))
            return sheets
        finally:
            if book is not None:
                book.Close(SaveChanges=False)
            shutil.rmtree(work, ignore_errors=True)

    def export(self, source: Path, sheets: list[SheetInfo], options: Options, dest: Path) -> int:
        self.start()
        work = Path(tempfile.mkdtemp(prefix="batchpdf_xls_"))
        book = None
        try:
            local = work / f"book{source.suffix.lower()}"
            shutil.copyfile(source, local)
            book = self.app.Workbooks.Open(
                str(local),
                UpdateLinks=0,
                ReadOnly=False,
                IgnoreReadOnlyRecommended=True,
                AddToMru=False,
            )
            parts: list[Path] = []
            for index, info in enumerate(sheets, start=1):
                sheet = _sheet_by_name(book, info.name)
                try:
                    if int(sheet.Visible) != XL_VISIBLE:
                        sheet.Visible = XL_VISIBLE
                except Exception as exc:  # noqa: BLE001
                    raise RuntimeError(f"无法导出工作表“{info.name}”。") from exc
                orientation = choose_orientation(options.orientation, info.cols, info.rows)
                _apply_excel_page_setup(
                    self.app,
                    sheet,
                    paper=options.paper,
                    orientation=orientation,
                    fit_one_page=options.fit_one_page,
                    print_area=info.print_area,
                    margin_cm=options.margin_cm,
                )
                part = work / f"sheet_{index:03d}.pdf"
                sheet.ExportAsFixedFormat(XL_PDF, str(part))
                parts.append(part)
            if not parts:
                raise RuntimeError("没有选中的工作表。")
            if len(parts) == 1:
                _publish(parts[0], dest)
            else:
                merge_pdfs(parts, dest)
            return page_count(dest)
        finally:
            if book is not None:
                try:
                    book.Close(SaveChanges=False)
                except Exception:
                    pass
            shutil.rmtree(work, ignore_errors=True)


class WordSession:
    def __init__(self) -> None:
        self.app = None
        self.pid: int | None = None
        self.progid = ""

    def start(self) -> None:
        if self.app is not None:
            return
        import win32com.client

        _ensure_com()
        errors: list[str] = []
        for progid in ("Word.Application", "Kwps.Application", "wps.Application"):
            try:
                self.app = win32com.client.DispatchEx(progid)
                self.progid = progid
                break
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{progid}: {short_error(exc)}")
        if self.app is None:
            raise OfficeMissing("没有可用的 Word。" + " ".join(errors))
        self.app.Visible = False
        self.app.DisplayAlerts = 0

    def stop(self) -> None:
        app = self.app
        pid = self.pid
        self.app = None
        self.pid = None
        _release_office_app(app, pid)

    def export(self, source: Path, dest: Path) -> int:
        self.start()
        work = Path(tempfile.mkdtemp(prefix="batchpdf_doc_"))
        document = None
        try:
            local = work / f"doc{source.suffix.lower()}"
            shutil.copyfile(source, local)
            pdf = work / "out.pdf"
            document = self.app.Documents.Open(
                FileName=str(local),
                ConfirmConversions=False,
                ReadOnly=True,
                AddToRecentFiles=False,
                Visible=False,
                NoEncodingDialog=True,
            )
            document.ExportAsFixedFormat(str(pdf), WD_PDF)
            self.pid = _window_pid(document)
            _publish(pdf, dest)
            return page_count(dest)
        finally:
            if document is not None:
                try:
                    document.Close(False)
                except Exception:
                    pass
            shutil.rmtree(work, ignore_errors=True)


def export_with_libreoffice(source: Path, dest: Path, sheets: list[SheetInfo] | None, options: Options | None) -> int:
    soffice = find_soffice()
    if soffice is None:
        raise OfficeMissing("未安装 Microsoft Office，也未找到 LibreOffice。")
    work = Path(tempfile.mkdtemp(prefix="batchpdf_lo_"))
    try:
        prepared = source
        if sheets is not None and options is not None and source.suffix.lower() in OPENPYXL_EXTS:
            prepared = work / "prepared.xlsx"
            prepare_xlsx(source, sheets, options, prepared)
        profile = (work / "profile").as_uri()
        outdir = work / "out"
        outdir.mkdir()
        command = [
            str(soffice),
            f"-env:UserInstallation={profile}",
            "--headless",
            "--norestore",
            "--nolockcheck",
            "--nologo",
            "--convert-to",
            "pdf",
            "--outdir",
            str(outdir),
            str(prepared),
        ]
        completed = subprocess.run(command, capture_output=True, text=True, timeout=180, check=False)
        produced = next(outdir.glob("*.pdf"), None)
        if completed.returncode != 0 or produced is None or produced.stat().st_size == 0:
            detail = (completed.stderr or completed.stdout or "").strip()
            raise RuntimeError(detail or "LibreOffice 没有生成 PDF。")
        _publish(produced, dest)
        return page_count(dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def prepare_xlsx(source: Path, sheets: list[SheetInfo], options: Options, dest: Path) -> None:
    import openpyxl

    workbook = openpyxl.load_workbook(source)
    keep = {sheet.name for sheet in sheets}
    for name in list(workbook.sheetnames):
        if name not in keep and len(workbook.sheetnames) > 1:
            del workbook[name]
    info_by_name = {sheet.name: sheet for sheet in sheets}
    margin_inch = options.margin_cm / 2.54
    for worksheet in workbook.worksheets:
        info = info_by_name.get(worksheet.title)
        cols = info.cols if info else 0
        rows = info.rows if info else 0
        orientation = choose_orientation(options.orientation, cols, rows)
        worksheet.page_setup.paperSize = PAPER_CODE.get(options.paper, 9)
        worksheet.page_setup.orientation = orientation
        worksheet.page_setup.fitToWidth = 1
        worksheet.page_setup.fitToHeight = 1 if options.fit_one_page else 0
        worksheet.page_setup.scale = None
        worksheet.sheet_properties.pageSetUpPr.fitToPage = True
        worksheet.page_setup.horizontalCentered = True
        worksheet.page_margins.left = margin_inch
        worksheet.page_margins.right = margin_inch
        worksheet.page_margins.top = margin_inch
        worksheet.page_margins.bottom = margin_inch
        worksheet.sheet_state = "visible"
        if info and info.print_area:
            worksheet.print_area = info.print_area
    dest.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(dest)
    workbook.close()


def load_excel_sheets(session: ExcelSession, source: Path, selected: list[str] | None) -> tuple[list[SheetInfo], list[str]]:
    sheets, missing = resolve_sheets(source, selected)
    if sheets or source.suffix.lower() in OPENPYXL_EXTS or source.suffix.lower() == ".xls":
        return sheets, missing
    com_sheets = session.list_sheets(source)
    if selected is None:
        from .sheets import default_selection

        names = default_selection(com_sheets)
    else:
        names = list(selected)
    by_name = {sheet.name: sheet for sheet in com_sheets}
    chosen = [by_name[name] for name in names if name in by_name]
    missing = [name for name in names if name not in by_name]
    return chosen, missing


def _apply_excel_page_setup(excel, sheet, *, paper: str, orientation: str, fit_one_page: bool, print_area: str, margin_cm: float) -> None:
    """宽度固定缩进一页。FitToPagesTall=False 时行多自动分页，不能把高度也压成一页。"""
    try:
        excel.PrintCommunication = False
    except Exception:
        pass
    page_setup = sheet.PageSetup
    page_setup.PaperSize = PAPER_CODE.get(paper, 9)
    page_setup.Orientation = 2 if orientation == "landscape" else 1
    margin = excel.CentimetersToPoints(margin_cm)
    small = excel.CentimetersToPoints(0.6)
    page_setup.LeftMargin = margin
    page_setup.RightMargin = margin
    page_setup.TopMargin = margin
    page_setup.BottomMargin = margin
    page_setup.HeaderMargin = small
    page_setup.FooterMargin = small
    page_setup.CenterHorizontally = True
    tall = 1 if fit_one_page else False
    page_setup.Zoom = False
    page_setup.FitToPagesWide = 1
    page_setup.FitToPagesTall = tall
    if print_area:
        page_setup.PrintArea = print_area
    try:
        excel.PrintCommunication = True
    except Exception:
        pass
    page_setup.Zoom = False
    page_setup.FitToPagesWide = 1
    page_setup.FitToPagesTall = tall


def _sheet_by_name(book, name: str):
    try:
        return book.Worksheets(name)
    except Exception:
        return book.Sheets(name)


def _com_bounds(sheet) -> tuple[int, int, str]:
    try:
        used = sheet.UsedRange
        rows = int(used.Rows.Count)
        cols = int(used.Columns.Count)
        if rows <= 0 or cols <= 0:
            return 0, 0, ""
        address = str(used.Address).replace("$", "")
        return rows, cols, address
    except Exception:
        return 0, 0, ""


def _publish(temp_pdf: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    shutil.copyfile(temp_pdf, partial)
    partial.replace(dest)


def _release_office_app(app, pid: int | None) -> None:
    # 正常会话先通过 COM 退出，避免强杀后释放代理触发 RPC 异常。
    if app is None or (pid and not _pid_alive(pid)):
        return
    try:
        app.Quit()
    except Exception:
        # 只回收本会话记录的进程，绝不按名称结束用户的 Office。
        if pid and _pid_alive(pid):
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False)


def _window_pid(document) -> int | None:
    try:
        import win32process

        hwnd = int(document.ActiveWindow.Hwnd)
        return int(win32process.GetWindowThreadProcessId(hwnd)[1])
    except Exception:
        return None


def _pid_alive(pid: int) -> bool:
    import ctypes

    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return False
    ctypes.windll.kernel32.CloseHandle(handle)
    return True


def iter_openpyxl_sheets(path: Path) -> list[SheetInfo]:
    return list_sheets(path)
