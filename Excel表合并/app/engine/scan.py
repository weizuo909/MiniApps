from __future__ import annotations

from datetime import datetime, time
from pathlib import Path

from openpyxl import load_workbook

from .mapping import unique_headers
from .models import READABLE_BUT_UNSUPPORTED, SUPPORTED_SUFFIXES, SheetRef, SheetScan


def cell_to_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime):
        if value.time() == time(0, 0, 0) and value.microsecond == 0:
            return value.strftime("%Y-%m-%d")
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, float):
        if abs(value - round(value)) < 1e-9:
            return str(int(round(value)))
        text = format(value, ".12g")
        return text
    return str(value).strip()


def detect_header_row(rows: list[list[object]], max_scan: int = 20) -> int:
    best_index = 1
    best_score = -1
    for index, row in enumerate(rows[:max_scan], start=1):
        values = [cell_to_text(item) for item in row if cell_to_text(item)]
        if not values:
            continue
        textish = sum(1 for item in values if any(ch.isalpha() or "\u4e00" <= ch <= "\u9fff" for ch in item))
        score = textish * 3 + len(values)
        if score > best_score:
            best_score = score
            best_index = index
    return best_index


def iter_excel_files(path: Path, recursive: bool = True) -> list[Path]:
    path = Path(path)
    if path.is_file():
        return [path]
    pattern = "**/*" if recursive else "*"
    files: list[Path] = []
    for item in sorted(path.glob(pattern)):
        if item.is_file() and item.suffix.lower() in SUPPORTED_SUFFIXES | READABLE_BUT_UNSUPPORTED:
            files.append(item)
    return files


def _read_csv_rows(path: Path) -> list[list[object]]:
    import csv

    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                reader = csv.reader(handle)
                return [list(row) for row in reader]
        except UnicodeDecodeError as exc:
            last_error = exc
    raise UnicodeDecodeError("csv", b"", 0, 1, f"无法解码 CSV：{path.name} ({last_error})")


def _read_xlsx_rows(path: Path, sheet_name: str | None = None) -> tuple[str, list[list[object]], list[str]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        names = list(workbook.sheetnames)
        if sheet_name is None:
            return names[0] if names else "", [], names
        if sheet_name not in workbook.sheetnames:
            raise ValueError(f"找不到工作表：{sheet_name}")
        worksheet = workbook[sheet_name]
        rows: list[list[object]] = []
        for row in worksheet.iter_rows(values_only=True):
            rows.append(list(row))
        return sheet_name, rows, names
    finally:
        workbook.close()


def _scan_xlsx(ref: SheetRef, auto_header: bool, preview_rows: int) -> SheetScan:
    workbook = load_workbook(ref.path, read_only=True, data_only=True)
    try:
        if ref.sheet_name not in workbook.sheetnames:
            raise ValueError(f"找不到工作表：{ref.sheet_name}")
        worksheet = workbook[ref.sheet_name]
        iterator = worksheet.iter_rows(values_only=True)
        sample: list[list[object]] = []
        for index, row in enumerate(iterator, start=1):
            sample.append(list(row))
            if index >= 20:
                break
        if not sample:
            return SheetScan(ref=ref, headers=[], raw_headers=[], data_rows=0, error="工作表为空")
        header_row = detect_header_row(sample) if auto_header else max(1, ref.header_row)
        raw: list[str] = []
        headers: list[str] = []
        preview: list[list[str]] = []
        data_rows = 0

        def consume(index: int, row: list[object]) -> None:
            nonlocal raw, headers, data_rows
            if index < header_row:
                return
            if index == header_row:
                raw = [cell_to_text(item) for item in row]
                while raw and raw[-1] == "":
                    raw.pop()
                headers = unique_headers(raw)
                return
            values = [cell_to_text(item) for item in row[: len(headers)]]
            if len(values) < len(headers):
                values.extend([""] * (len(headers) - len(values)))
            if not any(values):
                return
            data_rows += 1
            if len(preview) < preview_rows:
                preview.append(values)

        for index, row in enumerate(sample, start=1):
            consume(index, row)
        for index, row in enumerate(iterator, start=len(sample) + 1):
            consume(index, list(row))
        actual = SheetRef(path=Path(ref.path), sheet_name=ref.sheet_name, header_row=header_row)
        return SheetScan(ref=actual, headers=headers, raw_headers=raw, data_rows=data_rows, preview_rows=preview)
    finally:
        workbook.close()


def list_sheets(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return [path.stem]
    if suffix in READABLE_BUT_UNSUPPORTED:
        raise ValueError(f"{path.suffix} 请先另存为 .xlsx 后再合并：{path.name}")
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的文件类型：{path.name}")
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def scan_path(path: Path) -> list[str]:
    return list_sheets(Path(path))


def scan_sheet(ref: SheetRef, auto_header: bool = False, preview_rows: int = 5) -> SheetScan:
    path = Path(ref.path)
    suffix = path.suffix.lower()
    try:
        if suffix in READABLE_BUT_UNSUPPORTED:
            raise ValueError(f"{suffix} 请先另存为 .xlsx 后再合并：{path.name}")
        if suffix == ".csv":
            rows = _read_csv_rows(path)
            if not rows:
                return SheetScan(ref=ref, headers=[], raw_headers=[], data_rows=0, error="工作表为空")
            header_row = detect_header_row(rows) if auto_header else max(1, ref.header_row)
            raw = [cell_to_text(item) for item in rows[header_row - 1]]
            while raw and raw[-1] == "":
                raw.pop()
            headers = unique_headers(raw)
            nonempty = [
                [cell_to_text(item) for item in row[: len(headers)]]
                for row in rows[header_row:]
                if any(cell_to_text(item) for item in row)
            ]
            actual_ref = SheetRef(path=path, sheet_name=path.stem, header_row=header_row)
            return SheetScan(
                ref=actual_ref,
                headers=headers,
                raw_headers=raw,
                data_rows=len(nonempty),
                preview_rows=nonempty[:preview_rows],
            )
        if suffix in SUPPORTED_SUFFIXES:
            return _scan_xlsx(ref, auto_header, preview_rows)
        raise ValueError(f"不支持的文件类型：{path.name}")
    except Exception as exc:  # noqa: BLE001 - surface file-level errors to the UI
        return SheetScan(
            ref=ref,
            headers=[],
            raw_headers=[],
            data_rows=0,
            error=str(exc),
        )
