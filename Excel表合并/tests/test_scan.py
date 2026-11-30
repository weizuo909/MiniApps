from pathlib import Path

from openpyxl import Workbook

from app.engine.models import SheetRef
from app.engine.scan import list_sheets, scan_sheet


def test_scan_second_sheet_and_header_row(tmp_path: Path):
    path = tmp_path / "多表.xlsx"
    book = Workbook()
    first = book.active
    first.title = "封面"
    first.append(["本页不是表头"])
    second = book.create_sheet("明细")
    second.append(["忽略"])
    second.append(["商品", "数量"])
    second.append(["茶叶", 2])
    second.append(["杯子", 1])
    book.save(path)
    assert list_sheets(path) == ["封面", "明细"]
    scan = scan_sheet(SheetRef(path, "明细", header_row=2))
    assert scan.error is None
    assert scan.headers == ["商品", "数量"]
    assert scan.data_rows == 2


def test_scan_csv_gbk(tmp_path: Path):
    path = tmp_path / "名单.csv"
    path.write_bytes("姓名,金额\n张三,12\n".encode("gbk"))
    scan = scan_sheet(SheetRef(path, path.stem))
    assert scan.error is None
    assert scan.headers == ["姓名", "金额"]
    assert scan.data_rows == 1
