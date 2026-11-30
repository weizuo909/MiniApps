from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

EXCEL_EXTS = {".xls", ".xlsx", ".xlsm", ".xlsb", ".xlt", ".xltx", ".xltm"}
WORD_EXTS = {".doc", ".docx", ".docm", ".rtf", ".odt"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif"}
PDF_EXTS = {".pdf"}
OPENPYXL_EXTS = {".xlsx", ".xlsm", ".xltx", ".xltm"}

PAPER_CODE = {"A4": 9, "A3": 8, "Letter": 1}
PAPER_POINTS = {
    "A4": (595.2756, 841.8898),
    "A3": (841.8898, 1190.5512),
    "Letter": (612.0, 792.0),
}
PAPER_LABELS = ("A4", "A3", "Letter")


def kind_of(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in EXCEL_EXTS:
        return "excel"
    if ext in WORD_EXTS:
        return "word"
    if ext in IMAGE_EXTS:
        return "image"
    if ext in PDF_EXTS:
        return "pdf"
    return None


def kind_label(kind: str) -> str:
    return {"excel": "Excel", "word": "Word", "image": "图片", "pdf": "PDF"}.get(kind, kind)


def page_points(paper: str, orientation: str) -> tuple[float, float]:
    width, height = PAPER_POINTS.get(paper, PAPER_POINTS["A4"])
    if orientation == "landscape":
        return height, width
    return width, height


def choose_orientation(mode: str, cols: int, rows: int) -> str:
    if mode == "portrait":
        return "portrait"
    if mode == "landscape":
        return "landscape"
    if cols > rows:
        return "landscape"
    return "portrait"


def choose_image_orientation(mode: str, width: int, height: int) -> str:
    if mode == "portrait":
        return "portrait"
    if mode == "landscape":
        return "landscape"
    if width >= height:
        return "landscape"
    return "portrait"


_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def safe_stem(name: str, fallback: str = "合并文档") -> str:
    cleaned = _INVALID.sub("_", name).strip().strip(".")
    return cleaned or fallback


@dataclass
class SheetInfo:
    name: str
    state: str
    rows: int
    cols: int
    print_area: str

    @property
    def visible(self) -> bool:
        return self.state == "visible"


@dataclass
class JobSpec:
    job_id: str
    source: Path
    kind: str
    selected_sheets: list[str] | None = None


@dataclass
class Options:
    output_dir: Path | None
    paper: str = "A4"
    orientation: str = "auto"
    fit_one_page: bool = False
    overwrite: bool = False
    merge: bool = False
    merge_name: str = "合并文档.pdf"
    margin_cm: float = 1.2


@dataclass
class FileResult:
    job_id: str
    source: Path
    ok: bool
    output: Path | None = None
    pages: int = 0
    message: str = ""


@dataclass
class BatchResult:
    files: list[FileResult] = field(default_factory=list)
    merged: Path | None = None
    merge_pages: int = 0
    merge_message: str = ""
    cancelled: bool = False

    @property
    def ok_count(self) -> int:
        return sum(1 for item in self.files if item.ok)

    @property
    def fail_count(self) -> int:
        return sum(1 for item in self.files if not item.ok)
