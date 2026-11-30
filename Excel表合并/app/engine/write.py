from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet


HEADER_FILL = PatternFill("solid", fgColor="1B6B45")
HEADER_FONT = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
BODY_FONT = Font(name="微软雅黑", size=11, color="15231C")
THIN = Border(
    left=Side(style="thin", color="C5D5CB"),
    right=Side(style="thin", color="C5D5CB"),
    top=Side(style="thin", color="C5D5CB"),
    bottom=Side(style="thin", color="C5D5CB"),
)


def unique_output_path(path: Path) -> Path:
    path = Path(path)
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix or ".xlsx"
    parent = path.parent
    index = 2
    while True:
        candidate = parent / f"{stem}_{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def default_output_path(first_source: Path | None, directory: Path | None = None) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    folder = Path(directory) if directory else (first_source.parent if first_source else Path.cwd())
    return unique_output_path(folder / f"字段合并结果_{stamp}.xlsx")


def _style_sheet(worksheet: Worksheet, column_count: int, row_count: int) -> None:
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = worksheet.dimensions
    worksheet.row_dimensions[1].height = 22
    for cell in worksheet[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN
    for row in worksheet.iter_rows(min_row=2, max_row=row_count + 1, max_col=column_count):
        for cell in row:
            cell.font = BODY_FONT
            cell.alignment = Alignment(vertical="center")
            cell.border = THIN
    for index in range(1, column_count + 1):
        letter = get_column_letter(index)
        values = [str(worksheet.cell(1, index).value or "")]
        for row_index in range(2, min(row_count + 1, 80) + 1):
            values.append(str(worksheet.cell(row_index, index).value or ""))
        width = min(40, max(10, max(len(item) for item in values) + 2))
        worksheet.column_dimensions[letter].width = width


def write_workbook(frame: pd.DataFrame, path: Path, sheet_name: str = "合并结果") -> Path:
    path = unique_output_path(Path(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    safe_name = (sheet_name or "合并结果")[:31]
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name=safe_name, index=False)
        worksheet = writer.book[safe_name]
        _style_sheet(worksheet, len(frame.columns) or 1, len(frame))
    return path
