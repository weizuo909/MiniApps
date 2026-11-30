from __future__ import annotations

import shutil
import threading
from pathlib import Path

from .image_pdf import images_to_pdf
from .merge_pdf import merge_pdfs, page_count
from .models import BatchResult, FileResult, JobSpec, Options, kind_label
from .naming import beside_folder, merge_pdf_path, output_pdf_path
from .office import (
    ExcelSession,
    OfficeMissing,
    WordSession,
    export_with_libreoffice,
    find_soffice,
    load_excel_sheets,
    short_error,
)


def run_batch(
    jobs: list[JobSpec],
    options: Options,
    *,
    on_log=None,
    on_file=None,
    on_progress=None,
    cancel: threading.Event | None = None,
) -> BatchResult:
    result = BatchResult()
    total = len(jobs)
    excel = ExcelSession()
    word = WordSession()
    pythoncom = _com_initialize()
    try:
        for index, job in enumerate(jobs, start=1):
            if cancel is not None and cancel.is_set():
                result.cancelled = True
                result.files.append(FileResult(job.job_id, job.source, False, message="已取消"))
                _emit_file(on_file, job.job_id, "已取消", "已取消")
                continue
            _emit_progress(on_progress, index - 1, total)
            _emit_file(on_file, job.job_id, "转换中", "正在转换")
            _log(on_log, f"[{index}/{total}] {job.source.name}")
            try:
                output, pages, note = _convert_job(job, options, excel, word)
                message = f"{pages} 页" if pages else "已完成"
                if note:
                    _log(on_log, f"  {note}")
                    message = f"{message}，{note}"
                result.files.append(FileResult(job.job_id, job.source, True, output, pages, message))
                _emit_file(on_file, job.job_id, "完成", message)
                _log(on_log, f"  已写出 {output}")
            except Exception as exc:  # noqa: BLE001
                excel.stop()
                word.stop()
                message = short_error(exc)
                result.files.append(FileResult(job.job_id, job.source, False, message=message))
                _emit_file(on_file, job.job_id, "失败", message)
                _log(on_log, f"  失败：{message}")
        _emit_progress(on_progress, total, total)
        if options.merge and not result.cancelled:
            ok_paths = [item.output for item in result.files if item.ok and item.output]
            if not ok_paths:
                result.merge_message = "没有成功的 PDF，未生成合并文件。"
                _log(on_log, result.merge_message)
            else:
                source = _first_source(jobs, result)
                folder = options.output_dir or beside_folder(source)
                merged = merge_pdf_path(folder, options.merge_name, options.overwrite)
                try:
                    pages = merge_pdfs(ok_paths, merged)
                except Exception as exc:  # noqa: BLE001
                    result.merge_message = short_error(exc)
                    _log(on_log, f"合并失败：{result.merge_message}")
                else:
                    result.merged = merged
                    result.merge_pages = pages
                    result.merge_message = f"已合并 {pages} 页"
                    _log(on_log, f"合并完成：{merged}")
        elif options.merge and result.cancelled:
            result.merge_message = "已取消，未合并。"
    finally:
        excel.stop()
        word.stop()
        if pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
    return result


def _com_initialize():
    try:
        import pythoncom
    except Exception:
        return None
    pythoncom.CoInitialize()
    return pythoncom


def _convert_job(job: JobSpec, options: Options, excel: ExcelSession, word: WordSession) -> tuple[Path, int, str]:
    folder = options.output_dir or beside_folder(job.source)
    dest = output_pdf_path(job.source, folder, options.overwrite)
    if job.kind == "image":
        pages = images_to_pdf([job.source], dest, paper=options.paper, orientation_mode=options.orientation, margin_cm=options.margin_cm)
        return dest, pages, ""
    if job.kind == "pdf":
        if dest.resolve() != job.source.resolve():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(job.source, dest)
        return dest, page_count(dest), ""
    if job.kind == "excel":
        return _convert_excel(job, options, excel, dest)
    if job.kind == "word":
        return _convert_word(job, word, dest)
    raise RuntimeError(f"不支持的文件：{job.source.name}")


def _convert_excel(job: JobSpec, options: Options, excel: ExcelSession, dest: Path) -> tuple[Path, int, str]:
    note = ""
    try:
        sheets, missing = load_excel_sheets(excel, job.source, job.selected_sheets)
    except OfficeMissing:
        sheets, missing = _sheets_without_excel(job)
        if not sheets and job.source.suffix.lower() not in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
            raise
    if missing:
        note = "找不到工作表：" + "、".join(missing)
    if not sheets:
        raise RuntimeError("没有可导出的工作表。")
    names = "、".join(sheet.name for sheet in sheets)
    wide_note = "按页宽缩放"
    if options.fit_one_page:
        wide_note = "缩进单页"
    detail = f"{names}，{wide_note}"
    try:
        pages = excel.export(job.source, sheets, options, dest)
        engine = "Excel"
    except OfficeMissing:
        if find_soffice() is None:
            raise RuntimeError("未安装 Microsoft Excel 或 WPS，也没有 LibreOffice，无法转换表格。") from None
        pages = export_with_libreoffice(job.source, dest, sheets, options)
        engine = "LibreOffice"
    if any(sheet.cols >= 15 for sheet in sheets) and not options.fit_one_page:
        detail += "。列较多，字号会缩小以保证不超出页宽"
    return dest, pages, f"{engine}：{detail}" + (f"。{note}" if note else "")


def _sheets_without_excel(job: JobSpec):
    from .sheets import resolve_sheets

    return resolve_sheets(job.source, job.selected_sheets)


def _convert_word(job: JobSpec, word: WordSession, dest: Path) -> tuple[Path, int, str]:
    try:
        pages = word.export(job.source, dest)
        return dest, pages, "Word"
    except OfficeMissing:
        if find_soffice() is None:
            raise RuntimeError("未安装 Microsoft Word 或 WPS，也没有 LibreOffice，无法转换文档。") from None
        pages = export_with_libreoffice(job.source, dest, None, None)
        return dest, pages, "LibreOffice"


def _first_source(jobs: list[JobSpec], result: BatchResult) -> Path:
    for item in result.files:
        if item.ok:
            return item.source
    return jobs[0].source


def _log(callback, text: str) -> None:
    if callback is not None:
        callback(text)


def _emit_file(callback, job_id: str, status: str, message: str) -> None:
    if callback is not None:
        callback(job_id, status, message)


def _emit_progress(callback, done: int, total: int) -> None:
    if callback is not None:
        callback(done, total)


def describe_job(kind: str) -> str:
    return kind_label(kind)
