# -*- coding: utf-8 -*-
"""
Excel / Word 文字批量替换核心逻辑。

策略（按优先级）：
1) 优先使用本机已安装的 Microsoft Excel / Word（COM）原地替换：
   - 兼容 .xls/.xlsx/.xlsm 与 .doc/.docx 等
   - 由 Office 自身保存，避免 openpyxl 重写导致的“内容有问题/修复”提示
   - 使用独立实例（DispatchEx），不抢占用户已打开的窗口
2) COM 不可用时，对 OOXML（xlsx/docx）做包内 XML 文本节点替换，
   不重写整个工作簿结构，尽量不破坏样式与兼容性。
3) 默认不产生任何 .bak 或其它多余文件。
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable
from xml.etree import ElementTree as ET

APP_NAME = "文字批量替换工具"
APP_VERSION = "1.3.0"

# 现代 + 旧版，统一由引擎分流
EXCEL_SUFFIXES = {".xlsx", ".xlsm", ".xltx", ".xltm", ".xls", ".xlsb", ".xlt"}
WORD_SUFFIXES = {".docx", ".dotx", ".docm", ".doc", ".dot"}
OOXML_EXCEL = {".xlsx", ".xlsm", ".xltx", ".xltm"}
OOXML_WORD = {".docx", ".dotx", ".docm"}
LEGACY_EXCEL = {".xls", ".xlsb", ".xlt"}
LEGACY_WORD = {".doc", ".dot"}

SKIP_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "__pycache__",
    ".git",
    "node_modules",
    "_internal",
    "src",
    "build",
    "dist",
}

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"

# Excel COM 常量
XL_PART = 2
XL_BY_ROWS = 1
XL_CELL_TYPE_CONSTANTS = 2
XL_CELL_TYPE_FORMULAS = -4123

# Word COM 常量
WD_FIND_CONTINUE = 1
WD_REPLACE_ALL = 2
WD_REPLACE_ONE = 1
WD_ALERTS_NONE = 0
WD_FORMAT_DOCUMENT = 0
WD_FORMAT_XML_DOCUMENT = 12  # docx
WD_FORMAT_DOCUMENT_97 = 0  # doc

LogFn = Callable[[str], None]
ProgressFn = Callable[[int, int, str], None]


@dataclass
class ReplacePair:
    """一组查找 → 替换规则。"""
    find: str
    replace: str = ""


@dataclass
class ReplaceOptions:
    """支持多组规则：按顺序依次执行 A→B、C→D…"""
    pairs: list[ReplacePair] = field(default_factory=list)
    case_sensitive: bool = True
    include_subfolders: bool = True
    process_excel: bool = True
    process_word: bool = True
    # 兼容旧参数：始终不生成多余文件（忽略 True）
    backup: bool = False
    replace_sheet_names: bool = False
    replace_in_formulas: bool = False

    def active_pairs(self) -> list[ReplacePair]:
        return [p for p in self.pairs if p.find != ""]

    def apply_to_text(self, text: str) -> tuple[str, int]:
        """对单段文本依次应用全部规则，返回 (新文本, 替换次数)。"""
        if text is None:
            return text, 0
        total = 0
        out = text
        for pair in self.active_pairs():
            n = _count(out, pair.find, self.case_sensitive)
            if n:
                out = _replace_text(out, pair.find, pair.replace, self.case_sensitive)
                total += n
        return out, total

    def count_in_text(self, text: str) -> int:
        if text is None:
            return 0
        # 按顺序模拟替换后累计每次命中（与 apply 一致）
        _, n = self.apply_to_text(text)
        return n

    def summary_lines(self) -> list[str]:
        lines = []
        for i, p in enumerate(self.active_pairs(), 1):
            lines.append(f"{i}. {p.find!r} → {p.replace!r}")
        return lines


@dataclass
class FileResult:
    path: Path
    kind: str  # excel / word / skip / error
    replacements: int = 0
    message: str = ""
    ok: bool = True
    engine: str = ""


@dataclass
class BatchResult:
    files: list[FileResult] = field(default_factory=list)
    total_replacements: int = 0
    processed: int = 0
    skipped: int = 0
    failed: int = 0
    legacy_skipped: int = 0

    def add(self, item: FileResult) -> None:
        self.files.append(item)
        if item.kind == "skip":
            self.skipped += 1
        elif not item.ok or item.kind == "error":
            self.failed += 1
        else:
            self.processed += 1
            self.total_replacements += item.replacements


# ---------------------------------------------------------------------------
# 通用文本
# ---------------------------------------------------------------------------

def _contains(haystack: str, needle: str, case_sensitive: bool) -> bool:
    if not needle or haystack is None:
        return False
    if case_sensitive:
        return needle in haystack
    return needle.lower() in haystack.lower()


def _count(haystack: str, needle: str, case_sensitive: bool) -> int:
    if not needle or not haystack:
        return 0
    if case_sensitive:
        return haystack.count(needle)
    lower_h = haystack.lower()
    lower_n = needle.lower()
    count = start = 0
    nlen = len(lower_n)
    while True:
        idx = lower_h.find(lower_n, start)
        if idx < 0:
            break
        count += 1
        start = idx + nlen
    return count


def _replace_text(haystack: str, needle: str, repl: str, case_sensitive: bool) -> str:
    if not needle or haystack is None:
        return haystack
    if case_sensitive:
        return haystack.replace(needle, repl)
    lower_h = haystack.lower()
    lower_n = needle.lower()
    nlen = len(needle)
    parts: list[str] = []
    start = 0
    while True:
        idx = lower_h.find(lower_n, start)
        if idx < 0:
            parts.append(haystack[start:])
            break
        parts.append(haystack[start:idx])
        parts.append(repl)
        start = idx + nlen
    return "".join(parts)


def _count_in_com_values(values, needle: str, case_sensitive: bool) -> int:
    """统计 Excel UsedRange.Value 中的匹配次数。"""
    if values is None:
        return 0
    total = 0
    if isinstance(values, str):
        return _count(values, needle, case_sensitive)
    if isinstance(values, (int, float)):
        return 0
    try:
        # 二维
        for row in values:
            if row is None:
                continue
            if isinstance(row, str):
                total += _count(row, needle, case_sensitive)
                continue
            if not isinstance(row, (tuple, list)):
                # 单列时可能是标量行
                if isinstance(row, str):
                    total += _count(row, needle, case_sensitive)
                continue
            for cell in row:
                if isinstance(cell, str):
                    total += _count(cell, needle, case_sensitive)
    except TypeError:
        # 一维或标量
        if isinstance(values, str):
            total += _count(values, needle, case_sensitive)
    return total


# ---------------------------------------------------------------------------
# COM 会话（Excel / Word）
# ---------------------------------------------------------------------------

class ComOffice:
    """批量任务共用的独立 Office 实例。"""

    EXCEL_PROGS = (
        "Excel.Application",
        "Ket.Application",
        "ET.Application",
    )
    WORD_PROGS = (
        "Word.Application",
        "Kwps.Application",
        "WPS.Application",
        "wps.Application",
    )

    def __init__(self) -> None:
        self.excel = None
        self.word = None
        self.excel_name = ""
        self.word_name = ""
        self._excel_error = ""
        self._word_error = ""
        self._com_ready = False

    def init_thread(self) -> None:
        try:
            import pythoncom

            pythoncom.CoInitialize()
            self._com_ready = True
        except Exception:
            self._com_ready = False

    def uninit_thread(self) -> None:
        self.close()
        if self._com_ready:
            try:
                import pythoncom

                pythoncom.CoUninitialize()
            except Exception:
                pass
            self._com_ready = False

    def _dispatch(self, progs: tuple[str, ...]):
        import win32com.client  # type: ignore

        errors: list[str] = []
        for prog in progs:
            try:
                app = win32com.client.DispatchEx(prog)
                return app, prog
            except Exception as exc:
                errors.append(f"{prog}: {exc}")
        raise RuntimeError("；".join(errors) if errors else "无可用 COM 组件")

    def ensure_excel(self):
        if self.excel is not None:
            return self.excel
        try:
            app, prog = self._dispatch(self.EXCEL_PROGS)
            app.Visible = False
            app.DisplayAlerts = False
            try:
                app.ScreenUpdating = False
            except Exception:
                pass
            try:
                app.AskToUpdateLinks = False
            except Exception:
                pass
            try:
                app.EnableEvents = False
            except Exception:
                pass
            self.excel = app
            self.excel_name = prog
            return app
        except Exception as exc:
            self._excel_error = str(exc)
            raise

    def ensure_word(self):
        if self.word is not None:
            return self.word
        try:
            app, prog = self._dispatch(self.WORD_PROGS)
            app.Visible = False
            try:
                app.DisplayAlerts = WD_ALERTS_NONE
            except Exception:
                pass
            try:
                app.ScreenUpdating = False
            except Exception:
                pass
            self.word = app
            self.word_name = prog
            return app
        except Exception as exc:
            self._word_error = str(exc)
            raise

    def close(self) -> None:
        if self.excel is not None:
            try:
                self.excel.DisplayAlerts = False
            except Exception:
                pass
            try:
                # 关闭残留工作簿
                while self.excel.Workbooks.Count > 0:
                    self.excel.Workbooks(1).Close(SaveChanges=False)
            except Exception:
                pass
            try:
                self.excel.Quit()
            except Exception:
                pass
            self.excel = None
        if self.word is not None:
            try:
                while self.word.Documents.Count > 0:
                    self.word.Documents(1).Close(SaveChanges=False)
            except Exception:
                pass
            try:
                self.word.Quit()
            except Exception:
                pass
            self.word = None


def replace_excel_com(path: Path, opts: ReplaceOptions, office: ComOffice) -> FileResult:
    abs_path = str(path.resolve())
    excel = office.ensure_excel()
    wb = None
    total = 0
    pairs = opts.active_pairs()
    try:
        wb = excel.Workbooks.Open(
            abs_path,
            UpdateLinks=0,
            ReadOnly=False,
            IgnoreReadOnlyRecommended=True,
            Notify=False,
            AddToMru=False,
        )
        for i in range(1, wb.Worksheets.Count + 1):
            ws = wb.Worksheets(i)
            try:
                used = ws.UsedRange
            except Exception:
                used = None
            if used is not None:
                for pair in pairs:
                    try:
                        total += _count_in_com_values(
                            used.Value, pair.find, opts.case_sensitive
                        )
                    except Exception:
                        pass
                    try:
                        rng = used.SpecialCells(XL_CELL_TYPE_CONSTANTS)
                        rng.Replace(
                            What=pair.find,
                            Replacement=pair.replace,
                            LookAt=XL_PART,
                            SearchOrder=XL_BY_ROWS,
                            MatchCase=opts.case_sensitive,
                            MatchByte=False,
                            SearchFormat=False,
                            ReplaceFormat=False,
                        )
                    except Exception:
                        pass
                    if opts.replace_in_formulas:
                        try:
                            rng = used.SpecialCells(XL_CELL_TYPE_FORMULAS)
                            rng.Replace(
                                What=pair.find,
                                Replacement=pair.replace,
                                LookAt=XL_PART,
                                SearchOrder=XL_BY_ROWS,
                                MatchCase=opts.case_sensitive,
                                MatchByte=False,
                                SearchFormat=False,
                                ReplaceFormat=False,
                            )
                        except Exception:
                            pass
                    # 替换后 UsedRange 值已变，下一条规则在新文本上生效
                    try:
                        used = ws.UsedRange
                    except Exception:
                        pass

            # 页眉页脚：多规则依次应用
            try:
                for attr in (
                    "LeftHeader",
                    "CenterHeader",
                    "RightHeader",
                    "LeftFooter",
                    "CenterFooter",
                    "RightFooter",
                ):
                    try:
                        text = getattr(ws.PageSetup, attr) or ""
                        if isinstance(text, str) and text:
                            new_text, n = opts.apply_to_text(text)
                            if n:
                                setattr(ws.PageSetup, attr, new_text)
                                total += n
                    except Exception:
                        pass
            except Exception:
                pass

        if opts.replace_sheet_names:
            for i in range(wb.Worksheets.Count, 0, -1):
                ws = wb.Worksheets(i)
                name = ws.Name
                new_name, n = opts.apply_to_text(name)
                new_name = (new_name or name)[:31]
                if n and new_name and new_name != name:
                    try:
                        ws.Name = new_name
                        total += n
                    except Exception:
                        pass

        wb.Save()
        wb.Close(SaveChanges=False)
        wb = None
        return FileResult(
            path=path,
            kind="excel",
            replacements=total,
            message=f"已处理（{office.excel_name}）" if total else f"无匹配（{office.excel_name}）",
            ok=True,
            engine="com-excel",
        )
    except Exception as exc:
        if wb is not None:
            try:
                wb.Close(SaveChanges=False)
            except Exception:
                pass
        return FileResult(
            path=path,
            kind="error",
            ok=False,
            message=f"Excel COM 失败：{exc}",
            engine="com-excel",
        )


def _word_find_replace_one(
    find_obj,
    find_text: str,
    replace_text: str,
    case_sensitive: bool,
) -> None:
    """单条规则 ReplaceAll。"""
    try:
        find_obj.ClearFormatting()
        find_obj.Replacement.ClearFormatting()
    except Exception:
        pass
    try:
        find_obj.Execute(
            FindText=find_text,
            MatchCase=bool(case_sensitive),
            MatchWholeWord=False,
            MatchWildcards=False,
            MatchSoundsLike=False,
            MatchAllWordForms=False,
            Forward=True,
            Wrap=WD_FIND_CONTINUE,
            Format=False,
            ReplaceWith=replace_text,
            Replace=WD_REPLACE_ALL,
        )
    except Exception:
        pass


def _word_replace_in_story(story_range, opts: ReplaceOptions) -> int:
    try:
        text = ""
        try:
            text = str(story_range.Text or "")
        except Exception:
            text = ""
        pre = 0
        # 预估次数：按顺序模拟
        sim = text
        for pair in opts.active_pairs():
            n = _count(sim, pair.find, opts.case_sensitive)
            if n:
                pre += n
                sim = _replace_text(sim, pair.find, pair.replace, opts.case_sensitive)
        if pre == 0:
            return 0
        for pair in opts.active_pairs():
            _word_find_replace_one(
                story_range.Find, pair.find, pair.replace, opts.case_sensitive
            )
        return pre
    except Exception:
        return 0


def replace_word_com(path: Path, opts: ReplaceOptions, office: ComOffice) -> FileResult:
    abs_path = str(path.resolve())
    word = office.ensure_word()
    doc = None
    total = 0
    try:
        doc = word.Documents.Open(
            abs_path,
            ConfirmConversions=False,
            ReadOnly=False,
            AddToRecentFiles=False,
            Visible=False,
            NoEncodingDialog=True,
        )

        # 正文
        total += max(0, _word_replace_in_story(doc.Content, opts))

        # 各节页眉页脚
        try:
            for i in range(1, doc.Sections.Count + 1):
                section = doc.Sections(i)
                for headers in (section.Headers, section.Footers):
                    for j in range(1, headers.Count + 1):
                        try:
                            hf = headers(j)
                            if getattr(hf, "Exists", True):
                                total += max(0, _word_replace_in_story(hf.Range, opts))
                        except Exception:
                            pass
        except Exception:
            pass

        # 文本框 / 形状
        try:
            for i in range(1, doc.Shapes.Count + 1):
                shape = doc.Shapes(i)
                try:
                    if shape.TextFrame.HasText:
                        total += max(
                            0, _word_replace_in_story(shape.TextFrame.TextRange, opts)
                        )
                except Exception:
                    pass
        except Exception:
            pass

        try:
            for i in range(1, doc.InlineShapes.Count + 1):
                pass  # 行内形状一般无文本框处理
        except Exception:
            pass

        doc.Save()
        doc.Close(SaveChanges=False)
        doc = None
        msg_n = total if total >= 0 else 0
        return FileResult(
            path=path,
            kind="word",
            replacements=msg_n,
            message=f"已处理（{office.word_name}）" if msg_n else f"无匹配（{office.word_name}）",
            ok=True,
            engine="com-word",
        )
    except Exception as exc:
        if doc is not None:
            try:
                doc.Close(SaveChanges=False)
            except Exception:
                pass
        return FileResult(
            path=path,
            kind="error",
            ok=False,
            message=f"Word COM 失败：{exc}",
            engine="com-word",
        )


# ---------------------------------------------------------------------------
# OOXML 安全替换（不重写工作簿，避免修复提示）
# ---------------------------------------------------------------------------

def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _replace_text_nodes(root: ET.Element, tag_names: set[str], opts: ReplaceOptions) -> int:
    total = 0
    for el in root.iter():
        if _local(el.tag) not in tag_names:
            continue
        if el.text:
            new_t, n = opts.apply_to_text(el.text)
            if n:
                el.text = new_t
                total += n
        if el.tail:
            new_t, n = opts.apply_to_text(el.tail)
            if n:
                el.tail = new_t
                total += n
    return total


def _replace_sheet_names_workbook_xml(xml_bytes: bytes, opts: ReplaceOptions) -> tuple[bytes, int]:
    total = 0
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return xml_bytes, 0
    for el in root.iter():
        if _local(el.tag) == "sheet":
            name = el.attrib.get("name")
            if name:
                new_name, n = opts.apply_to_text(name)
                new_name = (new_name or name)[:31]
                if n and new_name and new_name != name:
                    total += n
                    el.set("name", new_name)
    if total == 0:
        return xml_bytes, 0
    return ET.tostring(root, encoding="utf-8", xml_declaration=True), total


def _process_xml_part(data: bytes, kind: str, opts: ReplaceOptions) -> tuple[bytes, int]:
    """kind: excel-ss | excel-sheet | word"""
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return data, 0

    total = 0
    if kind == "excel-ss":
        total = _replace_text_nodes(root, {"t"}, opts)
    elif kind == "excel-sheet":
        total = _replace_text_nodes(root, {"t"}, opts)
        for el in root.iter():
            loc = _local(el.tag)
            if loc in {
                "oddHeader",
                "oddFooter",
                "evenHeader",
                "evenFooter",
                "firstHeader",
                "firstFooter",
            }:
                if el.text:
                    new_t, n = opts.apply_to_text(el.text)
                    if n:
                        el.text = new_t
                        total += n
        if opts.replace_in_formulas:
            for el in root.iter():
                if _local(el.tag) == "f" and el.text:
                    new_t, n = opts.apply_to_text(el.text)
                    if n:
                        el.text = new_t
                        total += n
    elif kind == "word":
        total = _replace_text_nodes(root, {"t"}, opts)
    else:
        return data, 0

    if total == 0:
        return data, 0
    out = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return out, total

def replace_excel_ooxml(path: Path, opts: ReplaceOptions) -> FileResult:
    """包内替换，不经过 openpyxl 重写，降低 Excel 修复提示风险。"""
    try:
        with zipfile.ZipFile(path, "r") as zin:
            names = zin.namelist()
            blobs = {n: zin.read(n) for n in names}
    except Exception as exc:
        return FileResult(
            path=path, kind="error", ok=False, message=f"无法读取 Excel 包：{exc}", engine="ooxml"
        )

    total = 0
    changed = False

    for name, data in list(blobs.items()):
        low = name.replace("\\", "/").lower()
        if low == "xl/sharedstrings.xml":
            new_data, n = _process_xml_part(data, "excel-ss", opts)
            if n:
                blobs[name] = new_data
                total += n
                changed = True
        elif low.startswith("xl/worksheets/sheet") and low.endswith(".xml"):
            new_data, n = _process_xml_part(data, "excel-sheet", opts)
            if n:
                blobs[name] = new_data
                total += n
                changed = True
        elif low == "xl/workbook.xml" and opts.replace_sheet_names:
            new_data, n = _replace_sheet_names_workbook_xml(data, opts)
            if n:
                blobs[name] = new_data
                total += n
                changed = True
        elif "comment" in low and low.endswith(".xml"):
            new_data, n = _process_xml_part(data, "excel-ss", opts)
            if n:
                blobs[name] = new_data
                total += n
                changed = True

    if not changed:
        return FileResult(
            path=path,
            kind="excel",
            replacements=0,
            message="无匹配（OOXML）",
            ok=True,
            engine="ooxml",
        )

    # 原子写回：写临时文件再替换，不留 .bak
    tmp_fd, tmp_name = tempfile.mkstemp(suffix=path.suffix, dir=str(path.parent))
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for name in names:
                zout.writestr(name, blobs[name])
        # 原地替换
        os.replace(str(tmp_path), str(path))
    except Exception as exc:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass
        return FileResult(
            path=path,
            kind="error",
            ok=False,
            message=f"保存 Excel 失败：{exc}",
            engine="ooxml",
        )

    return FileResult(
        path=path,
        kind="excel",
        replacements=total,
        message="已处理（OOXML）",
        ok=True,
        engine="ooxml",
    )


def replace_word_ooxml(path: Path, opts: ReplaceOptions) -> FileResult:
    try:
        with zipfile.ZipFile(path, "r") as zin:
            names = zin.namelist()
            blobs = {n: zin.read(n) for n in names}
    except Exception as exc:
        return FileResult(
            path=path, kind="error", ok=False, message=f"无法读取 Word 包：{exc}", engine="ooxml"
        )

    total = 0
    changed = False
    for name, data in list(blobs.items()):
        low = name.replace("\\", "/").lower()
        if not low.endswith(".xml"):
            continue
        if not (
            low.startswith("word/document")
            or low.startswith("word/header")
            or low.startswith("word/footer")
            or low.startswith("word/footnotes")
            or low.startswith("word/endnotes")
            or "glossary" in low
        ):
            continue
        new_data, n = _process_xml_part(data, "word", opts)
        if n:
            blobs[name] = new_data
            total += n
            changed = True

    if not changed:
        return FileResult(
            path=path,
            kind="word",
            replacements=0,
            message="无匹配（OOXML）",
            ok=True,
            engine="ooxml",
        )

    tmp_fd, tmp_name = tempfile.mkstemp(suffix=path.suffix, dir=str(path.parent))
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for name in names:
                zout.writestr(name, blobs[name])
        os.replace(str(tmp_path), str(path))
    except Exception as exc:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            pass
        return FileResult(
            path=path,
            kind="error",
            ok=False,
            message=f"保存 Word 失败：{exc}",
            engine="ooxml",
        )

    return FileResult(
        path=path,
        kind="word",
        replacements=total,
        message="已处理（OOXML）",
        ok=True,
        engine="ooxml",
    )


# ---------------------------------------------------------------------------
# 统一入口
# ---------------------------------------------------------------------------

def process_file(
    path: Path,
    opts: ReplaceOptions,
    office: ComOffice | None = None,
) -> FileResult:
    # 明确不产生备份文件
    path = Path(path)
    suf = path.suffix.lower()

    if not path.is_file():
        return FileResult(path=path, kind="error", ok=False, message="文件不存在")

    if path.name.startswith("~$"):
        return FileResult(path=path, kind="skip", message="跳过 Office 临时锁文件", ok=True)

    if suf in EXCEL_SUFFIXES:
        # 优先 COM（含 xls）— 由 Excel 自身保存，避免修复提示
        if office is not None:
            try:
                office.ensure_excel()
                result = replace_excel_com(path, opts, office)
                if result.ok or suf in LEGACY_EXCEL:
                    return result
                if suf in OOXML_EXCEL:
                    fb = replace_excel_ooxml(path, opts)
                    if fb.ok:
                        fb.message = f"{fb.message}（COM 失败后回退）"
                        return fb
                return result
            except Exception as exc:
                if suf in LEGACY_EXCEL:
                    return FileResult(
                        path=path,
                        kind="error",
                        ok=False,
                        message=f"需要安装 Excel/WPS 才能处理 {suf}：{exc}",
                    )
                return replace_excel_ooxml(path, opts)
        if suf in LEGACY_EXCEL:
            return FileResult(
                path=path,
                kind="error",
                ok=False,
                message=f"需要安装 Microsoft Excel 或 WPS 才能处理 {suf} 格式",
            )
        return replace_excel_ooxml(path, opts)

    if suf in WORD_SUFFIXES:
        if office is not None:
            try:
                office.ensure_word()
                result = replace_word_com(path, opts, office)
                if result.ok or suf in LEGACY_WORD:
                    return result
                if suf in OOXML_WORD:
                    fb = replace_word_ooxml(path, opts)
                    if fb.ok:
                        fb.message = f"{fb.message}（COM 失败后回退）"
                        return fb
                return result
            except Exception as exc:
                if suf in LEGACY_WORD:
                    return FileResult(
                        path=path,
                        kind="error",
                        ok=False,
                        message=f"需要安装 Word/WPS 才能处理 {suf}：{exc}",
                    )
                return replace_word_ooxml(path, opts)
        if suf in LEGACY_WORD:
            return FileResult(
                path=path,
                kind="error",
                ok=False,
                message=f"需要安装 Microsoft Word 或 WPS 才能处理 {suf} 格式",
            )
        return replace_word_ooxml(path, opts)

    return FileResult(path=path, kind="skip", ok=True, message="不支持的扩展名")


def collect_files(
    folder: Path,
    *,
    include_subfolders: bool,
    process_excel: bool,
    process_word: bool,
) -> list[Path]:
    supported: list[Path] = []
    if not folder.is_dir():
        return supported

    suffixes: set[str] = set()
    if process_excel:
        suffixes |= EXCEL_SUFFIXES
    if process_word:
        suffixes |= WORD_SUFFIXES

    def walk(base: Path):
        try:
            entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except PermissionError:
            return
        for entry in entries:
            name_l = entry.name.lower()
            if entry.is_dir():
                if name_l in SKIP_DIR_NAMES or name_l.startswith("."):
                    continue
                # 不进入以 . 开头的目录；也不把 .bak 当目录问题
                if include_subfolders:
                    walk(entry)
                continue
            if entry.name.startswith("~$"):
                continue
            # 忽略历史 bak / 临时
            if name_l.endswith(".bak") or ".bak." in name_l:
                continue
            if entry.suffix.lower() in suffixes:
                supported.append(entry)

    walk(folder)
    return supported


def _run_batch(
    files: list[Path],
    opts: ReplaceOptions,
    *,
    log: LogFn,
    progress: ProgressFn,
    should_stop: Callable[[], bool],
) -> BatchResult:
    result = BatchResult()
    total_n = len(files)
    if total_n == 0:
        log("未找到可处理的 Excel/Word 文件。")
        return result

    office = ComOffice()
    office.init_thread()
    try:
        # 预热：探测 COM，写入日志
        excel_ok = word_ok = False
        if opts.process_excel:
            try:
                office.ensure_excel()
                excel_ok = True
                log(f"Excel 引擎：COM（{office.excel_name}）— 兼容 xls/xlsx，保存更稳妥")
            except Exception as exc:
                log(f"Excel COM 不可用，xlsx 将使用 OOXML 安全替换：{exc}")
        if opts.process_word:
            try:
                office.ensure_word()
                word_ok = True
                log(f"Word 引擎：COM（{office.word_name}）— 兼容 doc/docx")
            except Exception as exc:
                log(f"Word COM 不可用，docx 将使用 OOXML 安全替换：{exc}")

        use_office = office if (excel_ok or word_ok) else None
        log(f"共 {total_n} 个文件待处理（不会生成 .bak 或其它多余文件）。")

        for i, path in enumerate(files, start=1):
            if should_stop():
                log("用户已停止。")
                break
            progress(i, total_n, str(path))
            log(f"[{i}/{total_n}] 处理：{path.name}")
            try:
                # 若某一类 COM 失败，process_file 内部会回退
                item = process_file(path, opts, office=use_office)
            except Exception as exc:
                item = FileResult(path=path, kind="error", ok=False, message=str(exc))
            result.add(item)
            if item.ok:
                eng = f"/{item.engine}" if item.engine else ""
                log(f"  → {item.message}{eng}，替换 {item.replacements} 处")
            else:
                log(f"  → 失败：{item.message}")
    finally:
        office.uninit_thread()

    log(
        f"完成：成功 {result.processed}，失败 {result.failed}，"
        f"跳过 {result.skipped}，合计替换 {result.total_replacements} 处。"
    )
    return result


def process_folder(
    folder: Path,
    opts: ReplaceOptions,
    *,
    log: LogFn | None = None,
    progress: ProgressFn | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> BatchResult:
    log = log or (lambda _m: None)
    progress = progress or (lambda _i, _n, _p: None)
    should_stop = should_stop or (lambda: False)

    if not opts.active_pairs():
        log("错误：至少需要一组有效的查找内容。")
        return BatchResult()

    files = collect_files(
        folder,
        include_subfolders=opts.include_subfolders,
        process_excel=opts.process_excel,
        process_word=opts.process_word,
    )
    return _run_batch(files, opts, log=log, progress=progress, should_stop=should_stop)


def process_paths(
    paths: Iterable[Path],
    opts: ReplaceOptions,
    *,
    log: LogFn | None = None,
    progress: ProgressFn | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> BatchResult:
    log = log or (lambda _m: None)
    progress = progress or (lambda _i, _n, _p: None)
    should_stop = should_stop or (lambda: False)

    if not opts.active_pairs():
        log("错误：至少需要一组有效的查找内容。")
        return BatchResult()

    files: list[Path] = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files.extend(
                collect_files(
                    p,
                    include_subfolders=opts.include_subfolders,
                    process_excel=opts.process_excel,
                    process_word=opts.process_word,
                )
            )
        elif p.is_file():
            suf = p.suffix.lower()
            if (suf in EXCEL_SUFFIXES and opts.process_excel) or (
                suf in WORD_SUFFIXES and opts.process_word
            ):
                files.append(p)

    seen = set()
    uniq: list[Path] = []
    for f in files:
        try:
            key = str(f.resolve()).lower()
        except Exception:
            key = str(f).lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append(f)

    return _run_batch(uniq, opts, log=log, progress=progress, should_stop=should_stop)
