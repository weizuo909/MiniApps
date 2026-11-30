from app.engine.mapping import match_key, normalize_header, suggest_bindings, unique_headers
from app.engine.models import SheetRef, SheetScan


def _scan(name: str, headers: list[str]) -> SheetScan:
    return SheetScan(
        ref=SheetRef(path=__import__("pathlib").Path(f"{name}.xlsx"), sheet_name="销售"),
        headers=headers,
        raw_headers=headers,
        data_rows=2,
    )


def test_normalize_header_strips_spaces_and_fullwidth():
    assert normalize_header("  姓　名  ") == "姓名"
    assert match_key("金额（元）") == "金额"


def test_unique_headers_fills_and_dedupes():
    assert unique_headers(["金额", "", "金额"]) == ["金额", "未命名列1", "金额_2"]


def test_suggest_bindings_maps_aliases():
    scans = [
        _scan("A", ["日期", "商品", "数量", "金额"]),
        _scan("B", ["日期", "品名", "数量", "销售额"]),
    ]
    bindings = suggest_bindings(scans)
    names = {item.output_name: item for item in bindings}
    assert "商品" in names
    mapped = names["商品"].sources
    assert any(value == "品名" for value in mapped.values())
    assert any(value == "商品" for value in mapped.values())
