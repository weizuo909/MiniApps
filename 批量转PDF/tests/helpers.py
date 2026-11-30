from __future__ import annotations

import zipfile
from pathlib import Path

import openpyxl
from openpyxl.styles import Font
from PIL import Image, ImageDraw


def make_wide_workbook(path: Path, rows: int = 200) -> None:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "宽表"
    headers = [f"列{index:02d}" for index in range(1, 19)]
    sheet.append(headers)
    for row in range(1, rows + 1):
        sheet.append([f"R{row}C{column}" for column in range(1, 19)])
    for column in sheet.iter_cols(min_row=1, max_row=1, max_col=18):
        column[0].font = Font(bold=True)
        sheet.column_dimensions[column[0].column_letter].width = 14
    hidden = workbook.create_sheet("不要")
    hidden.append(["不要导出这张"])
    second = workbook.create_sheet("第二张")
    second.append(["第二张标题", "值"])
    second.sheet_state = "visible"
    hidden.sheet_state = "hidden"
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    workbook.close()


def make_docx(path: Path, text: str) -> None:
    document = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body>
</w:document>"""
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""
    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", rels)
        archive.writestr("word/document.xml", document)


def make_image(path: Path, size: tuple[int, int], color: tuple[int, int, int], label: str) -> None:
    image = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, size[0] - 1, 40), fill=(255, 255, 255))
    draw.text((12, 10), label, fill=(20, 30, 40))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
