from __future__ import annotations

import ctypes
import os
import re
from functools import cmp_to_key
from pathlib import Path
from typing import TypeVar

from .models import kind_of

T = TypeVar("T")
_TOKEN = re.compile(r"(\d+)|(\D+)")


def collect_files(paths: list[Path]) -> tuple[list[Path], list[str]]:
    found: list[Path] = []
    notes: list[str] = []
    for path in paths:
        if path.is_dir():
            children = []
            for item in path.rglob("*"):
                if not item.is_file() or item.name.startswith("~$") or kind_of(item) is None:
                    continue
                relative = item.relative_to(path)
                if any(part == "PDF输出" for part in relative.parts):
                    continue
                children.append(item)
            if not children:
                notes.append(f"{path.name} 里没有 Excel、Word、图片或 PDF。")
            found.extend(sorted(children, key=lambda item: str(item).lower()))
            continue
        if not path.exists():
            notes.append(f"找不到文件：{path}")
            continue
        if path.name.startswith("~$"):
            continue
        if kind_of(path) is None:
            notes.append(f"暂不支持：{path.name}")
            continue
        found.append(path)
    return found, notes


def arrange_by_image_name(items: list[T], kind_of_item, name_of_item, *, descending: bool) -> list[T]:
    """把图片按文件名放回原来的位置。Excel、Word、PDF 的位置不动。"""
    images = [item for item in items if kind_of_item(item) == "image"]
    if len(images) < 2:
        return list(items)
    ordered = sorted(
        images,
        key=cmp_to_key(lambda left, right: _cmp_filename(name_of_item(left), name_of_item(right))),
        reverse=descending,
    )
    result = list(items)
    slots = [index for index, item in enumerate(result) if kind_of_item(item) == "image"]
    for slot, item in zip(slots, ordered):
        result[slot] = item
    return result


def _cmp_filename(left: str, right: str) -> int:
    if os.name == "nt":
        try:
            return int(_windows_logical_cmp(left, right))
        except (OSError, AttributeError):
            pass
    return _natural_cmp(left, right)


_LOGICAL_CMP = None


def _windows_logical_cmp(left: str, right: str) -> int:
    global _LOGICAL_CMP
    if _LOGICAL_CMP is None:
        compare = ctypes.windll.shlwapi.StrCmpLogicalW
        compare.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        compare.restype = ctypes.c_int
        _LOGICAL_CMP = compare
    return int(_LOGICAL_CMP(left, right))


def _natural_cmp(left: str, right: str) -> int:
    def tokens(value: str) -> list[tuple[int, object]]:
        parsed: list[tuple[int, object]] = []
        for digits, text in _TOKEN.findall(value.casefold()):
            if digits:
                parsed.append((0, int(digits)))
            else:
                parsed.append((1, text))
        return parsed

    left_key = tokens(left)
    right_key = tokens(right)
    if left_key < right_key:
        return -1
    if left_key > right_key:
        return 1
    return 0
