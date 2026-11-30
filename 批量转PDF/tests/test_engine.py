from __future__ import annotations

import hashlib
from pathlib import Path

import openpyxl
from pypdf import PdfReader

from app.engine.files import arrange_by_image_name, collect_files
from app.engine.image_pdf import images_to_pdf
from app.engine.merge_pdf import merge_pdfs
from app.engine.models import Options, SheetInfo, choose_orientation, page_points
from app.engine.naming import output_pdf_path, unique_path
from app.engine.office import _is_libreoffice, prepare_xlsx
from app.engine.sheets import default_selection, list_sheets, sheet_summary
from tests.helpers import make_image, make_wide_workbook


def test_sheet_selection_and_print_area(tmp_path: Path) -> None:
    source = tmp_path / "wide.xlsx"
    make_wide_workbook(source, rows=20)
    sheets = list_sheets(source)
    by_name = {sheet.name: sheet for sheet in sheets}
    assert default_selection(sheets) == ["宽表", "第二张"]
    assert by_name["不要"].state == "hidden"
    assert by_name["宽表"].cols == 18
    assert by_name["宽表"].print_area == "A1:R21"
    assert "第二张" in sheet_summary(sheets, ["第二张"])


def test_npm_soffice_cmd_is_not_libreoffice(tmp_path: Path) -> None:
    command = tmp_path / "soffice.CMD"
    command.write_text("@echo off\r\n", encoding="utf-8")
    assert _is_libreoffice(command) is False


def test_orientation_follows_shape() -> None:
    assert choose_orientation("auto", 18, 200) == "portrait"
    assert choose_orientation("auto", 12, 3) == "landscape"
    assert choose_orientation("portrait", 12, 3) == "portrait"
    assert page_points("A4", "landscape")[0] > page_points("A4", "portrait")[0]


def test_prepare_xlsx_fits_width_and_drops_other_sheets(tmp_path: Path) -> None:
    source = tmp_path / "wide.xlsx"
    make_wide_workbook(source, rows=8)
    sheets = [sheet for sheet in list_sheets(source) if sheet.name == "宽表"]
    dest = tmp_path / "prepared.xlsx"
    prepare_xlsx(source, sheets, Options(output_dir=tmp_path, orientation="portrait"), dest)
    workbook = openpyxl.load_workbook(dest)
    assert workbook.sheetnames == ["宽表"]
    sheet = workbook["宽表"]
    assert sheet.page_setup.fitToWidth == 1
    assert sheet.page_setup.fitToHeight in (0, None)
    assert sheet.sheet_properties.pageSetUpPr.fitToPage is True
    assert sheet.print_area.replace("$", "").endswith("A1:R9")
    assert sheet.page_setup.orientation == "portrait"


def test_image_page_does_not_exceed_paper(tmp_path: Path) -> None:
    wide = tmp_path / "wide.png"
    tall = tmp_path / "tall.png"
    make_image(wide, (2400, 600), (180, 70, 50), "WIDE")
    make_image(tall, (500, 1800), (30, 70, 110), "TALL")
    wide_pdf = tmp_path / "wide.pdf"
    tall_pdf = tmp_path / "tall.pdf"
    assert images_to_pdf([wide], wide_pdf, paper="A4", orientation_mode="auto", margin_cm=1.2) == 1
    assert images_to_pdf([tall], tall_pdf, paper="A4", orientation_mode="auto", margin_cm=1.2) == 1
    wide_box = PdfReader(str(wide_pdf)).pages[0].mediabox
    tall_box = PdfReader(str(tall_pdf)).pages[0].mediabox
    landscape = page_points("A4", "landscape")
    portrait = page_points("A4", "portrait")
    assert abs(float(wide_box.width) - landscape[0]) < 3
    assert abs(float(wide_box.height) - landscape[1]) < 3
    assert abs(float(tall_box.width) - portrait[0]) < 3
    assert abs(float(tall_box.height) - portrait[1]) < 3


def test_merge_keeps_order(tmp_path: Path) -> None:
    first = tmp_path / "a.png"
    second = tmp_path / "b.png"
    make_image(first, (400, 300), (200, 80, 60), "ONE")
    make_image(second, (300, 500), (40, 80, 120), "TWO")
    pdf_a = tmp_path / "a.pdf"
    pdf_b = tmp_path / "b.pdf"
    images_to_pdf([first], pdf_a, paper="A4", orientation_mode="portrait", margin_cm=1.2)
    images_to_pdf([second], pdf_b, paper="A4", orientation_mode="portrait", margin_cm=1.2)
    merged = tmp_path / "merged.pdf"
    assert merge_pdfs([pdf_a, pdf_b], merged) == 2
    reader = PdfReader(str(merged))
    assert len(reader.pages) == 2


def test_names_do_not_overwrite_source(tmp_path: Path) -> None:
    source = tmp_path / "报表.pdf"
    source.write_bytes(b"%PDF-1.4")
    dest = output_pdf_path(source, tmp_path, overwrite=True)
    assert dest.resolve() != source.resolve()
    existing = tmp_path / "结果.pdf"
    existing.write_bytes(b"x")
    assert unique_path(existing, overwrite=False).name == "结果 (1).pdf"


def test_collect_skips_unknown_and_temp(tmp_path: Path) -> None:
    (tmp_path / "a.xlsx").write_bytes(b"")
    (tmp_path / "~$a.xlsx").write_bytes(b"")
    (tmp_path / "note.txt").write_text("x", encoding="utf-8")
    found, notes = collect_files([tmp_path])
    assert [path.name for path in found] == ["a.xlsx"]
    assert notes == []
    _, skipped = collect_files([tmp_path / "note.txt"])
    assert skipped


def test_batch_merges_images_in_order(tmp_path: Path) -> None:
    from app.engine.batch import run_batch
    from app.engine.models import JobSpec

    first = tmp_path / "a.png"
    second = tmp_path / "b.png"
    make_image(first, (320, 200), (180, 70, 50), "ONE")
    make_image(second, (240, 360), (30, 70, 110), "TWO")
    out = tmp_path / "out"
    result = run_batch(
        [JobSpec("a", first, "image"), JobSpec("b", second, "image")],
        Options(output_dir=out, merge=True, merge_name="合并文档.pdf", orientation="portrait"),
    )
    assert result.fail_count == 0
    assert result.merged is not None
    assert result.merge_pages == 2
    assert result.merged.name == "合并文档.pdf"


def test_image_names_sort_numerically_without_moving_other_files(tmp_path: Path) -> None:
    names = ["10.png", "2.png", "1.png", "封面.pdf", "图2.jpg", "图10.jpg"]
    paths = []
    for name in names:
        path = tmp_path / name
        path.write_bytes(b"x")
        paths.append(path)
    ascending = arrange_by_image_name(paths, lambda item: "pdf" if item.suffix == ".pdf" else "image", lambda item: item.name, descending=False)
    assert ascending[3].name == "封面.pdf"
    image_names = [item.name for item in ascending if item.suffix != ".pdf"]
    assert image_names.index("1.png") < image_names.index("2.png") < image_names.index("10.png")
    assert image_names.index("图2.jpg") < image_names.index("图10.jpg")
    descending = arrange_by_image_name(paths, lambda item: "pdf" if item.suffix == ".pdf" else "image", lambda item: item.name, descending=True)
    image_names = [item.name for item in descending if item.suffix != ".pdf"]
    assert image_names.index("10.png") < image_names.index("2.png") < image_names.index("1.png")
    assert image_names.index("图10.jpg") < image_names.index("图2.jpg")
    assert descending[3].name == "封面.pdf"


def test_pdf_without_page_type_joins_merge(tmp_path: Path) -> None:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    from app.engine.batch import run_batch
    from app.engine.models import JobSpec

    source = tmp_path / "扫描.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=320, height=240)
    del page["/Type"]
    stream = DecodedStreamObject()
    stream.set_data(b"BT (KEEPME) Tj ET")
    page[NameObject("/Contents")] = stream
    with source.open("wb") as handle:
        writer.write(handle)
    image = tmp_path / "2.png"
    make_image(image, (200, 120), (20, 80, 90), "IMG")
    out = tmp_path / "out"
    result = run_batch(
        [JobSpec("pdf", source, "pdf"), JobSpec("img", image, "image")],
        Options(output_dir=out, merge=True, merge_name="合并.pdf", orientation="portrait"),
    )
    assert result.fail_count == 0, result.files
    assert result.merged is not None
    assert result.merge_pages == 2
    assert b"KEEPME" in result.merged.read_bytes()


def test_original_workbook_bytes_stay_put_for_prepare(tmp_path: Path) -> None:
    source = tmp_path / "wide.xlsx"
    make_wide_workbook(source, rows=3)
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    sheets = [SheetInfo("宽表", "visible", 4, 18, "A1:R4")]
    prepare_xlsx(source, sheets, Options(output_dir=tmp_path), tmp_path / "out.xlsx")
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before
