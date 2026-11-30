from pathlib import Path

from openpyxl import Workbook, load_workbook

from app.engine.mapping import suggest_bindings
from app.engine.merge import run_merge
from app.engine.models import MergeOptions, SheetRef
from app.engine.scan import scan_sheet
from app.engine.write import unique_output_path, write_workbook


def _write_sheet(path: Path, sheet: str, headers: list[str], rows: list[list[object]]) -> None:
    book = Workbook()
    ws = book.active
    ws.title = sheet
    ws.append(headers)
    for row in rows:
        ws.append(row)
    book.save(path)


def test_stack_merge_aligns_by_field(tmp_path: Path):
    left = tmp_path / "门店A.xlsx"
    right = tmp_path / "门店B.xlsx"
    _write_sheet(left, "销售", ["日期", "商品", "数量", "金额"], [["2026-01-01", "茶叶", 2, 80], ["", "", "", ""]])
    _write_sheet(right, "明细", ["日期", "品名", "数量", "销售额"], [["2026-01-02", "杯子", 1, 30]])
    scans = [
        scan_sheet(SheetRef(left, "销售")),
        scan_sheet(SheetRef(right, "明细")),
    ]
    assert all(scan.error is None for scan in scans)
    bindings = suggest_bindings(scans)
    result = run_merge(scans, bindings, MergeOptions(mode="stack", skip_empty_rows=True))
    assert result.rows == 2
    assert "来源文件" in result.columns
    goods = [str(item) for item in result.frame["商品"].tolist()]
    assert goods == ["茶叶", "杯子"]
    amounts = [str(item) for item in result.frame["金额"].tolist()]
    assert amounts == ["80", "30"]


def test_join_merge_on_key_field(tmp_path: Path):
    sales = tmp_path / "销售.xlsx"
    stock = tmp_path / "库存.xlsx"
    _write_sheet(sales, "销售", ["商品", "金额"], [["茶叶", 80], ["杯子", 30]])
    _write_sheet(stock, "库存", ["商品", "库存"], [["茶叶", 12], ["杯子", 4]])
    scans = [scan_sheet(SheetRef(sales, "销售")), scan_sheet(SheetRef(stock, "库存"))]
    bindings = suggest_bindings(scans)
    for item in bindings:
        item.is_key = item.output_name == "商品"
    result = run_merge(scans, bindings, MergeOptions(mode="join", join_how="left", add_source_file=False, add_source_sheet=False))
    assert result.rows == 2
    assert "库存" in result.columns
    tea = result.frame.loc[result.frame["商品"] == "茶叶"].iloc[0]
    assert str(tea["库存"]) == "12"


def test_write_never_overwrites(tmp_path: Path):
    first = tmp_path / "结果.xlsx"
    first.write_text("x", encoding="utf-8")
    assert unique_output_path(first).name == "结果_2.xlsx"


def test_write_workbook_styles(tmp_path: Path):
    import pandas as pd

    frame = pd.DataFrame({"商品": ["茶叶"], "金额": ["80"]})
    path = write_workbook(frame, tmp_path / "out.xlsx")
    book = load_workbook(path)
    ws = book.active
    assert ws["A1"].value == "商品"
    assert ws.freeze_panes == "A2"
    assert ws["A1"].font.color.rgb in {"00FFFFFF", "FFFFFF"}
