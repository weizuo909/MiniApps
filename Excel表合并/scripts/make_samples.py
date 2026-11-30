from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook


def write_book(path: Path, sheets: dict[str, tuple[list[str], list[list[object]]]]) -> None:
    book = Workbook()
    first = True
    for name, (headers, rows) in sheets.items():
        ws = book.active if first else book.create_sheet(name)
        if first:
            ws.title = name
            first = False
        ws.append(headers)
        for row in rows:
            ws.append(row)
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)


def main() -> None:
    root = Path(__file__).resolve().parents[1] / "samples"
    write_book(
        root / "门店A-销售.xlsx",
        {
            "销售": (
                ["日期", "商品", "数量", "金额", "门店"],
                [
                    ["2026-01-03", "铁观音", 2, 160, "东关店"],
                    ["2026-01-03", "盖碗", 1, 48, "东关店"],
                    ["2026-01-04", "普洱", 3, 210, "东关店"],
                ],
            ),
            "备注": (["说明"], [["东关店一月抽查样本，非客户真实数据"]]),
        },
    )
    write_book(
        root / "门店B-销售.xlsx",
        {
            "销售明细": (
                ["日期", "品名", "数量", "销售额", "店铺"],
                [
                    ["2026-01-03", "铁观音", 1, 80, "西街店"],
                    ["2026-01-05", "茶荷", 2, 36, "西街店"],
                ],
            )
        },
    )
    write_book(
        root / "库存对照.xlsx",
        {
            "库存": (
                ["商品", "库存", "单位"],
                [
                    ["铁观音", 18, "盒"],
                    ["盖碗", 6, "只"],
                    ["普洱", 9, "饼"],
                    ["茶荷", 12, "个"],
                ],
            )
        },
    )
    (root / "使用这三张表示例.txt").write_text(
        "1. 把「门店A-销售.xlsx」和「门店B-销售.xlsx」拖进程序，勾选销售表，纵向追加。\n"
        "2. 再加入「库存对照.xlsx」，改成横向关联，关键字段勾选「商品」。\n"
        "3. 预览后另存结果。这些是合成样本，不是客户资料。\n",
        encoding="utf-8",
    )
    print(root)


if __name__ == "__main__":
    main()
