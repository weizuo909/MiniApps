from __future__ import annotations

import hashlib
from pathlib import Path

from pypdf import PdfReader

from app.engine.batch import run_batch
from app.engine.models import JobSpec, Options
from app.engine.office import find_office_exe
from tests.helpers import make_docx, make_wide_workbook

import pytest

pytestmark = pytest.mark.skipif(find_office_exe("EXCEL.EXE") is None, reason="本机没有 Microsoft Excel")


def _text(path: Path) -> str:
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def test_excel_fit_width_selects_sheets_and_keeps_original(tmp_path: Path) -> None:
    source = tmp_path / "宽表.xlsx"
    make_wide_workbook(source, rows=200)
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    out = tmp_path / "out"
    result = run_batch(
        [JobSpec("1", source, "excel", ["宽表"])],
        Options(output_dir=out, paper="A4", orientation="portrait", fit_one_page=False),
    )
    assert result.fail_count == 0, result.files[0].message
    produced = result.files[0].output
    assert produced is not None and produced.exists()
    reader = PdfReader(str(produced))
    assert len(reader.pages) > 1
    box = reader.pages[0].mediabox
    assert 500 < float(box.width) < 700
    assert float(box.height) > float(box.width)
    text = _text(produced)
    assert "列01" in text and "列18" in text
    assert "R200C1" in text
    assert "不要导出" not in text
    assert "第二张标题" not in text
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


@pytest.mark.skipif(find_office_exe("WINWORD.EXE") is None, reason="本机没有 Microsoft Word")
def test_word_exports_pdf(tmp_path: Path) -> None:
    source = tmp_path / "说明.docx"
    make_docx(source, "批量转PDF探针正文")
    out = tmp_path / "out"
    result = run_batch([JobSpec("w", source, "word")], Options(output_dir=out))
    assert result.fail_count == 0, result.files[0].message
    text = "".join(_text(result.files[0].output).split())
    assert "批量转PDF探针正文" in text
