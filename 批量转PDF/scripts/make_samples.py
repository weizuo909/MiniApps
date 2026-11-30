from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.helpers import make_docx, make_image, make_wide_workbook


def main() -> None:
    folder = ROOT / "samples"
    folder.mkdir(parents=True, exist_ok=True)
    make_wide_workbook(folder / "宽表.xlsx", rows=40)
    make_docx(folder / "说明.docx", "这是批量转PDF的示例文档。")
    make_image(folder / "横图.png", (1600, 500), (196, 81, 58), "图片示例")
    print(folder)


if __name__ == "__main__":
    main()
