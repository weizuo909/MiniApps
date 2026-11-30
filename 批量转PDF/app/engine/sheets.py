from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter

from .models import OPENPYXL_EXTS, SheetInfo


def list_sheets(path: Path) -> list[SheetInfo]:
    ext = path.suffix.lower()
    if ext in OPENPYXL_EXTS:
        return _list_openpyxl(path)
    if ext == ".xls":
        return _list_xls(path)
    return []


def default_selection(sheets: list[SheetInfo]) -> list[str]:
    visible = [sheet.name for sheet in sheets if sheet.visible]
    if visible:
        return visible
    if sheets:
        return [sheets[0].name]
    return []


def sheet_summary(sheets: list[SheetInfo], selected: list[str] | None) -> str:
    if not sheets:
        return "全部可见工作表"
    chosen = default_selection(sheets) if selected is None else selected
    if not chosen:
        return "未选工作表"
    if len(chosen) == len(sheets):
        return f"全部 {len(sheets)} 个工作表"
    if len(chosen) <= 2:
        return "、".join(chosen)
    return f"{chosen[0]} 等 {len(chosen)} 个工作表"


def _list_openpyxl(path: Path) -> list[SheetInfo]:
    workbook = openpyxl.load_workbook(path, read_only=False, data_only=False)
    try:
        sheets: list[SheetInfo] = []
        for worksheet in workbook.worksheets:
            rows, cols, area = _bounds_from_cells(worksheet)
            sheets.append(
                SheetInfo(
                    name=worksheet.title,
                    state=worksheet.sheet_state or "visible",
                    rows=rows,
                    cols=cols,
                    print_area=area,
                )
            )
        return sheets
    finally:
        workbook.close()


def _bounds_from_cells(worksheet) -> tuple[int, int, str]:
    min_row = min_col = max_row = max_col = None
    cells = getattr(worksheet, "_cells", {})
    for (row, col), cell in cells.items():
        if cell.value in (None, ""):
            continue
        min_row = row if min_row is None else min(min_row, row)
        min_col = col if min_col is None else min(min_col, col)
        max_row = row if max_row is None else max(max_row, row)
        max_col = col if max_col is None else max(max_col, col)
    if min_row is None:
        return 0, 0, ""
    for merged in worksheet.merged_cells.ranges:
        start_col, start_row, end_col, end_row = merged.bounds
        if end_col < min_col or start_col > max_col or end_row < min_row or start_row > max_row:
            continue
        min_row = min(min_row, start_row)
        min_col = min(min_col, start_col)
        max_row = max(max_row, end_row)
        max_col = max(max_col, end_col)
    area = f"{get_column_letter(min_col)}{min_row}:{get_column_letter(max_col)}{max_row}"
    if min_row == max_row and min_col == max_col:
        area = f"{get_column_letter(min_col)}{min_row}"
    return max_row - min_row + 1, max_col - min_col + 1, area


def _list_xls(path: Path) -> list[SheetInfo]:
    import xlrd

    book = xlrd.open_workbook(str(path), on_demand=True)
    sheets: list[SheetInfo] = []
    try:
        for index in range(book.nsheets):
            sheet = book.sheet_by_index(index)
            visibility = int(getattr(sheet, "visibility", 0) or 0)
            state = {0: "visible", 1: "hidden", 2: "veryHidden"}.get(visibility, "visible")
            rows = int(sheet.nrows or 0)
            cols = int(sheet.ncols or 0)
            area = ""
            if rows > 0 and cols > 0:
                area = f"A1:{get_column_letter(cols)}{rows}"
            sheets.append(SheetInfo(sheet.name, state, rows, cols, area))
    finally:
        book.release_resources()
    return sheets


def resolve_sheets(path: Path, selected: list[str] | None) -> tuple[list[SheetInfo], list[str]]:
    sheets = list_sheets(path)
    if not sheets:
        return [], []
    if selected is None:
        names = default_selection(sheets)
    else:
        names = list(selected)
    by_name = {sheet.name: sheet for sheet in sheets}
    chosen = [by_name[name] for name in names if name in by_name]
    missing = [name for name in names if name not in by_name]
    return chosen, missing
