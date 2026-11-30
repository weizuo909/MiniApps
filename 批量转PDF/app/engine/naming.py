from __future__ import annotations

from pathlib import Path

from .models import safe_stem


def unique_path(path: Path, overwrite: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if overwrite or not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    number = 1
    while True:
        candidate = path.with_name(f"{stem} ({number}){suffix}")
        if not candidate.exists():
            return candidate
        number += 1


def output_pdf_path(source: Path, folder: Path, overwrite: bool) -> Path:
    dest = unique_path(folder / f"{source.stem}.pdf", overwrite)
    try:
        if dest.resolve() == source.resolve():
            dest = unique_path(folder / f"{source.stem}_副本.pdf", overwrite=False)
    except OSError:
        pass
    return dest


def merge_pdf_path(folder: Path, merge_name: str, overwrite: bool) -> Path:
    stem = safe_stem(Path(merge_name).stem or "合并文档")
    return unique_path(folder / f"{stem}.pdf", overwrite)


def beside_folder(source: Path) -> Path:
    return source.parent / "PDF输出"
