# -*- coding: utf-8 -*-
"""批量重命名核心逻辑"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable


APP_NAME = "批量重命名工具"
APP_VERSION = "1.0.0"


class RenameMode(str, Enum):
    """命名模式"""

    SEQUENCE = "sequence"  # 按序号命名：前缀 + 序号
    ADD_NUMBER = "add_number"  # 在原名上添加序号
    CUSTOM_PASTE = "custom_paste"  # 自定义粘贴（每行一个新名）


class NumberPosition(str, Enum):
    PREFIX = "prefix"  # 序号在前
    SUFFIX = "suffix"  # 序号在后


@dataclass
class RenameOptions:
    mode: RenameMode = RenameMode.SEQUENCE
    prefix: str = ""
    suffix: str = ""
    start: int = 1
    step: int = 1
    digits: int = 2  # 序号补零位数，0 表示不补零
    separator: str = "_"  # 原名与序号之间的分隔符（添加序号模式）
    number_position: NumberPosition = NumberPosition.SUFFIX
    keep_extension: bool = True
    custom_names: list[str] = field(default_factory=list)


@dataclass
class FileItem:
    path: Path
    original_name: str = ""

    def __post_init__(self):
        if not self.original_name:
            self.original_name = self.path.name


@dataclass
class PreviewRow:
    index: int
    old_path: Path
    old_name: str
    new_name: str
    new_path: Path
    status: str  # ok / same / conflict / invalid / missing
    message: str = ""


@dataclass
class RenameResult:
    success: int = 0
    skipped: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str) -> str:
    """清理非法文件名字符，保留扩展名分隔。"""
    name = name.strip().rstrip(". ")
    name = _INVALID_CHARS.sub("_", name)
    return name


def is_valid_filename(name: str) -> tuple[bool, str]:
    if not name or not name.strip():
        return False, "名称为空"
    if name in (".", ".."):
        return False, "非法名称"
    if _INVALID_CHARS.search(name):
        return False, "包含非法字符 \\ / : * ? \" < > |"
    if name.endswith(".") or name.endswith(" "):
        return False, "不能以点或空格结尾"
    stem = Path(name).stem.upper()
    if stem in _RESERVED:
        return False, f"系统保留名: {stem}"
    if len(name) > 240:
        return False, "名称过长"
    return True, ""


def format_number(n: int, digits: int) -> str:
    if digits and digits > 0:
        return f"{n:0{digits}d}"
    return str(n)


def split_stem_ext(filename: str, keep_extension: bool) -> tuple[str, str]:
    if not keep_extension:
        return filename, ""
    p = Path(filename)
    # 处理多重扩展如 .tar.gz 时仍按最后一段
    if p.suffix:
        return p.stem, p.suffix
    return filename, ""


def parse_custom_names(text: str) -> list[str]:
    """解析粘贴的自定义名称列表（按行）。空行忽略。"""
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line:
            lines.append(line)
    return lines


def build_new_name(
    original_name: str,
    seq_value: int,
    options: RenameOptions,
    custom_name: str | None = None,
) -> str:
    stem, ext = split_stem_ext(original_name, options.keep_extension)
    num = format_number(seq_value, options.digits)

    if options.mode == RenameMode.CUSTOM_PASTE:
        base = (custom_name or "").strip()
        if not base:
            return original_name
        # 若用户粘贴时已带扩展名，尊重其完整名；否则补原扩展名
        if options.keep_extension and not Path(base).suffix and ext:
            new_name = base + ext
        else:
            new_name = base
        return sanitize_filename(new_name)

    if options.mode == RenameMode.SEQUENCE:
        parts = [options.prefix, num, options.suffix]
        # 过滤空段，中间用空串直接拼接；prefix/num/suffix 用户可自控
        body = "".join(p for p in parts if p != "")
        # 若 prefix 与 num 都有内容且 prefix 不以分隔符结尾，仍按用户填写拼接
        new_name = body + ext
        return sanitize_filename(new_name)

    # ADD_NUMBER：在原名上添加序号
    sep = options.separator or ""
    if options.number_position == NumberPosition.PREFIX:
        body = f"{num}{sep}{stem}"
    else:
        body = f"{stem}{sep}{num}"
    if options.prefix:
        body = f"{options.prefix}{body}"
    if options.suffix:
        body = f"{body}{options.suffix}"
    new_name = body + ext
    return sanitize_filename(new_name)


def generate_preview(
    files: Iterable[FileItem],
    options: RenameOptions,
) -> list[PreviewRow]:
    items = list(files)
    rows: list[PreviewRow] = []
    # 预览阶段收集目标名，检测冲突
    target_map: dict[str, list[int]] = {}

    for i, item in enumerate(items):
        seq = options.start + i * options.step
        custom = None
        if options.mode == RenameMode.CUSTOM_PASTE:
            if i < len(options.custom_names):
                custom = options.custom_names[i]
            else:
                rows.append(
                    PreviewRow(
                        index=i + 1,
                        old_path=item.path,
                        old_name=item.original_name,
                        new_name=item.original_name,
                        new_path=item.path,
                        status="missing",
                        message="自定义名称不足",
                    )
                )
                continue

        new_name = build_new_name(item.original_name, seq, options, custom)
        new_path = item.path.with_name(new_name)
        ok, msg = is_valid_filename(new_name)

        if not ok:
            status = "invalid"
            message = msg
        elif new_name == item.original_name:
            status = "same"
            message = "名称未变"
        else:
            status = "ok"
            message = ""

        key = str(new_path.resolve()) if item.path.parent.exists() else str(new_path).lower()
        # 用小写路径键做 Windows 不区分大小写冲突检测
        key = str(new_path.parent / new_name).lower()
        target_map.setdefault(key, []).append(i)

        rows.append(
            PreviewRow(
                index=i + 1,
                old_path=item.path,
                old_name=item.original_name,
                new_name=new_name,
                new_path=new_path,
                status=status,
                message=message,
            )
        )

    # 标记批次内冲突
    for key, idxs in target_map.items():
        if len(idxs) > 1:
            for idx in idxs:
                row = rows[idx]
                if row.status in ("ok", "same"):
                    row.status = "conflict"
                    row.message = "与列表中其他文件新名冲突"

    # 本批次将腾出的路径（两阶段重命名可安全覆盖）
    vacating: set[str] = set()
    for row in rows:
        if row.status == "ok" and row.new_name.lower() != row.old_name.lower():
            try:
                vacating.add(str(row.old_path.resolve()).lower())
            except OSError:
                vacating.add(str(row.old_path).lower())

    # 标记与磁盘已有文件冲突（排除自身，以及将被腾出的目标）
    for row in rows:
        if row.status not in ("ok",):
            continue
        if not row.new_path.exists():
            continue
        try:
            old_key = str(row.old_path.resolve()).lower()
            new_key = str(row.new_path.resolve()).lower()
        except OSError:
            old_key = str(row.old_path).lower()
            new_key = str(row.new_path).lower()
        if new_key == old_key:
            continue
        if new_key in vacating:
            continue
        row.status = "conflict"
        row.message = "目标文件已存在"

    return rows


def apply_renames(rows: list[PreviewRow]) -> RenameResult:
    """
    执行重命名。仅处理 status=ok 的行。
    使用两阶段临时名，避免 A→B、B→A 循环冲突。
    """
    result = RenameResult()
    todo = [r for r in rows if r.status == "ok"]
    if not todo:
        for r in rows:
            if r.status == "same":
                result.skipped += 1
            elif r.status in ("conflict", "invalid", "missing"):
                result.failed += 1
                result.errors.append(f"{r.old_name}: {r.message or r.status}")
        return result

    # 阶段1：改到临时名
    temp_map: list[tuple[PreviewRow, Path]] = []
    for i, row in enumerate(todo):
        if not row.old_path.exists():
            result.failed += 1
            result.errors.append(f"{row.old_name}: 源文件不存在")
            continue
        temp_path = row.old_path.with_name(f".__rename_tmp_{i}_{row.old_path.name}")
        # 保证临时名唯一
        n = 0
        while temp_path.exists():
            n += 1
            temp_path = row.old_path.with_name(
                f".__rename_tmp_{i}_{n}_{row.old_path.name}"
            )
        try:
            row.old_path.rename(temp_path)
            temp_map.append((row, temp_path))
        except OSError as e:
            result.failed += 1
            result.errors.append(f"{row.old_name}: {e}")

    # 阶段2：临时名 → 最终名
    for row, temp_path in temp_map:
        try:
            final = temp_path.with_name(row.new_name)
            if final.exists():
                # 回滚尝试
                try:
                    temp_path.rename(row.old_path)
                except OSError:
                    pass
                result.failed += 1
                result.errors.append(f"{row.old_name} → {row.new_name}: 目标已存在")
                continue
            temp_path.rename(final)
            result.success += 1
        except OSError as e:
            try:
                if temp_path.exists():
                    temp_path.rename(row.old_path)
            except OSError:
                pass
            result.failed += 1
            result.errors.append(f"{row.old_name} → {row.new_name}: {e}")

    for r in rows:
        if r.status == "same":
            result.skipped += 1
        elif r.status in ("conflict", "invalid", "missing") and r not in todo:
            result.failed += 1
            if r.message:
                result.errors.append(f"{r.old_name}: {r.message}")

    return result
