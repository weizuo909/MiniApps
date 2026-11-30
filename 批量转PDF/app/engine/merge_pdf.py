from __future__ import annotations

from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    NameObject,
    NumberObject,
    is_null_or_none,
)


def page_count(path: Path) -> int:
    reader = _open_reader(path)
    return len(reader.pages)


def merge_pdfs(sources: list[Path], dest: Path) -> int:
    if not sources:
        raise RuntimeError("没有可以合并的 PDF。")
    writer = PdfWriter()
    for source in sources:
        part = _read_source(source)
        _append_writer(writer, part)
    count = len(writer.pages)
    if count == 0:
        raise RuntimeError("没有可以合并的页面。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    partial = dest.with_name(dest.name + ".part")
    with partial.open("wb") as handle:
        writer.write(handle)
    partial.replace(dest)
    return count


def _append_writer(writer: PdfWriter, part: PdfWriter) -> None:
    before = len(writer.pages)
    expected = before + len(part.pages)
    try:
        writer.append(part, import_outline=False)
    except Exception:
        if len(writer.pages) != before:
            raise
        for page in list(part.pages):
            _prepare_page(page)
            writer.add_page(page)
    if len(writer.pages) != expected:
        raise RuntimeError("合并后的页数与源文件不一致。")


def _read_source(source: Path) -> PdfWriter:
    try:
        return _collect_pages(source, strip_annots=False)
    except Exception:
        return _collect_pages(source, strip_annots=True)


def _collect_pages(source: Path, *, strip_annots: bool) -> PdfWriter:
    reader = _open_reader(source)
    part = PdfWriter()
    total = len(reader.pages)
    for index in range(total):
        page = reader.pages[index]
        try:
            _prepare_page(page)
            if strip_annots:
                _clear_annots(page)
            part.add_page(page)
        except Exception:
            if not strip_annots:
                raise
            try:
                _rebuild_page(part, page)
            except Exception as exc:
                raise RuntimeError(f"无法合并「{source.name}」第 {index + 1} 页。") from exc
    if len(part.pages) == 0:
        raise RuntimeError(f"PDF 没有页面：{source.name}")
    return part


def _open_reader(path: Path) -> PdfReader:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise RuntimeError(f"无法读取「{path.name}」。文件可能正在被占用。") from exc
    try:
        reader = PdfReader(BytesIO(data), strict=False)
    except Exception as exc:
        raise RuntimeError(f"无法打开「{path.name}」。") from exc
    if reader.is_encrypted:
        try:
            reader.decrypt(b"")
        except Exception:
            pass
    try:
        count = len(reader.pages)
    except Exception as exc:
        lowered = str(exc).lower()
        if "decrypt" in lowered or "password" in lowered or "encrypted" in lowered:
            raise RuntimeError(f"PDF 已加密，无法合并：{path.name}") from exc
        raise RuntimeError(f"无法读取「{path.name}」的页面。") from exc
    if count == 0:
        raise RuntimeError(f"PDF 没有页面：{path.name}")
    return reader


def _prepare_page(page) -> None:
    # 有些扫描件和打印件的页面字典没有 /Type /Page，pypdf 会直接拒绝加入合并。
    page[NameObject("/Type")] = NameObject("/Page")
    if "/Annots" not in page:
        return
    annots = page.get("/Annots")
    resolved = annots.get_object() if hasattr(annots, "get_object") else annots
    if is_null_or_none(resolved) or not isinstance(resolved, ArrayObject):
        _clear_annots(page)


def _clear_annots(page) -> None:
    try:
        del page["/Annots"]
    except Exception:
        page[NameObject("/Annots")] = ArrayObject()


def _rebuild_page(writer: PdfWriter, page) -> None:
    width, height = _page_size(page)
    blank = writer.add_blank_page(width=width, height=height)
    _prepare_page(blank)
    contents = page.get_contents()
    if contents is not None:
        stream = DecodedStreamObject()
        stream.set_data(contents.get_data())
        blank.replace_contents(stream)
    resources = page.get("/Resources")
    if resources is not None and not is_null_or_none(resources):
        resolved = resources.get_object() if hasattr(resources, "get_object") else resources
        try:
            blank[NameObject("/Resources")] = resolved.clone(writer)
        except Exception:
            blank[NameObject("/Resources")] = resolved
    rotate = page.get("/Rotate") or 0
    try:
        angle = int(rotate) % 360
    except (TypeError, ValueError):
        angle = 0
    if angle:
        blank[NameObject("/Rotate")] = NumberObject(angle)


def _page_size(page) -> tuple[float, float]:
    try:
        box = page.mediabox
        width = float(box.width)
        height = float(box.height)
    except Exception:
        return 595.2756, 841.8898
    if width < 2 or height < 2:
        return 595.2756, 841.8898
    return width, height
