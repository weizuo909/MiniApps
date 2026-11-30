# -*- coding: utf-8 -*-
"""
Excel 底色一键清除工具

仅清除工作簿中的单元格填充底色，不改动字体加粗、边框、对齐、数值与公式。
实现：直接改 xlsx/xlsm 包内 xl/styles.xml 的 fill 定义。

支持：批量拖入、列表预览、单条删除、批量处理。
"""

from __future__ import annotations

import io
import sys
import threading
import traceback
import zipfile
from pathlib import Path
from tkinter import (
    BOTH,
    BOTTOM,
    DISABLED,
    END,
    FLAT,
    LEFT,
    NORMAL,
    RIGHT,
    VERTICAL,
    X,
    Y,
    BooleanVar,
    Button,
    Canvas,
    Checkbutton,
    Frame,
    Label,
    Scrollbar,
    StringVar,
    Tk,
    filedialog,
    messagebox,
    scrolledtext,
)

from lxml import etree

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NSMAP = {"m": NS_MAIN}
RESERVED_FILL_TYPES = frozenset({None, "gray125", "none"})
SUPPORTED_SUFFIX = {".xlsx", ".xlsm"}

def _is_system_dark() -> bool:
    """读取 Windows 应用主题（AppsUseLightTheme=0 为深色）。"""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(val) == 0
    except Exception:
        return False


_C_LIGHT = {
    "bg": "#F4F6F9",
    "card": "#FFFFFF",
    "border": "#D8DEE9",
    "primary": "#2563EB",
    "primary_dark": "#1D4ED8",
    "primary_soft": "#EFF6FF",
    "success": "#059669",
    "success_soft": "#ECFDF5",
    "danger": "#DC2626",
    "danger_soft": "#FEF2F2",
    "danger_hover": "#FECACA",
    "warn": "#D97706",
    "text": "#111827",
    "muted": "#6B7280",
    "row_alt": "#F9FAFB",
    "btn_hover": "#E5E7EB",
    "log_bg": "#0F172A",
    "log_fg": "#E2E8F0",
}

_C_DARK = {
    "bg": "#0B1220",
    "card": "#111827",
    "border": "#334155",
    "primary": "#3B82F6",
    "primary_dark": "#2563EB",
    "primary_soft": "#1E3A5F",
    "success": "#22C55E",
    "success_soft": "#14532D",
    "danger": "#EF4444",
    "danger_soft": "#7F1D1D",
    "danger_hover": "#991B1B",
    "warn": "#F59E0B",
    "text": "#F8FAFC",
    "muted": "#94A3B8",
    "row_alt": "#0F172A",
    "btn_hover": "#1F2937",
    "log_bg": "#020617",
    "log_fg": "#E2E8F0",
}

# 启动时跟随系统亮/暗色；底色与字体配对，避免对比冲突
C = dict(_C_DARK if _is_system_dark() else _C_LIGHT)

FONT = {
    "title": ("Microsoft YaHei UI", 16, "bold"),
    "h2": ("Microsoft YaHei UI", 12, "bold"),
    "body": ("Microsoft YaHei UI", 10),
    "body_b": ("Microsoft YaHei UI", 10, "bold"),
    "small": ("Microsoft YaHei UI", 9),
    "drop": ("Microsoft YaHei UI", 13, "bold"),
    "btn": ("Microsoft YaHei UI", 11, "bold"),
    "btn_sm": ("Microsoft YaHei UI", 10),
    "mono": ("Consolas", 9),
    "name": ("Microsoft YaHei UI", 11, "bold"),
    "path": ("Microsoft YaHei UI", 9),
}

# 黄金比例 φ；窗口宽高比 ≈ φ:1，且不超过屏幕的 70%
PHI = 1.6180339887
SCREEN_MAX_RATIO = 0.70
SCREEN_PREF_RATIO = 0.55  # 默认约占屏宽 55%，更精致


# ---------------------------------------------------------------------------
# styles.xml 处理
# ---------------------------------------------------------------------------

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _is_visible_pattern_fill(pattern_fill) -> bool:
    return pattern_fill.get("patternType") not in RESERVED_FILL_TYPES


def _clear_pattern_fill(pattern_fill) -> bool:
    if not _is_visible_pattern_fill(pattern_fill):
        return False
    pattern_fill.set("patternType", "none")
    for child in list(pattern_fill):
        if _local(child.tag) in frozenset({"bgColor", "fgColor"}):
            pattern_fill.remove(child)
    return True


def _clear_fill_element(fill_el) -> bool:
    changed = False
    for child in list(fill_el):
        name = _local(child.tag)
        if name == "patternFill":
            if _clear_pattern_fill(child):
                changed = True
        elif name == "gradientFill":
            fill_el.remove(child)
            pf = etree.SubElement(fill_el, f"{{{NS_MAIN}}}patternFill")
            pf.set("patternType", "none")
            changed = True
    return changed


def clear_styles_xml(styles_xml: bytes) -> tuple[bytes, dict]:
    root = etree.fromstring(styles_xml)
    stats = {
        "fills_cleared": 0,
        "dxf_fills_cleared": 0,
        "cell_xfs_touched": 0,
    }

    fills = root.find("m:fills", NSMAP)
    fill_is_colored: list[bool] = []
    if fills is not None:
        for fill in fills.findall("m:fill", NSMAP):
            colored = False
            pf = fill.find("m:patternFill", NSMAP)
            if pf is not None and _is_visible_pattern_fill(pf):
                colored = True
            if fill.find("m:gradientFill", NSMAP) is not None:
                colored = True
            fill_is_colored.append(colored)
            if _clear_fill_element(fill):
                stats["fills_cleared"] += 1
        fills.set("count", str(len(fills.findall("m:fill", NSMAP))))

    for section in ("cellXfs", "cellStyleXfs"):
        xfs = root.find(f"m:{section}", NSMAP)
        if xfs is None:
            continue
        for xf in xfs.findall("m:xf", NSMAP):
            fill_id = xf.get("fillId")
            if fill_id is None:
                continue
            try:
                idx = int(fill_id)
            except ValueError:
                continue
            if 0 <= idx < len(fill_is_colored) and fill_is_colored[idx]:
                stats["cell_xfs_touched"] += 1

    dxfs = root.find("m:dxfs", NSMAP)
    if dxfs is not None:
        for dxf in dxfs.findall("m:dxf", NSMAP):
            fill = dxf.find("m:fill", NSMAP)
            if fill is None:
                continue
            pf = fill.find("m:patternFill", NSMAP)
            if pf is not None and pf.get("patternType") not in RESERVED_FILL_TYPES:
                if _clear_fill_element(fill):
                    stats["dxf_fills_cleared"] += 1
            elif fill.find("m:gradientFill", NSMAP) is not None:
                if _clear_fill_element(fill):
                    stats["dxf_fills_cleared"] += 1

    out = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    return out, stats


def clear_workbook_fills(path: str, overwrite: bool = False) -> tuple[str, dict]:
    src = Path(path)
    if not src.exists():
        raise FileNotFoundError(f"文件不存在: {path}")
    if src.suffix.lower() not in SUPPORTED_SUFFIX:
        raise ValueError("仅支持 .xlsx / .xlsm 文件（不支持旧版 .xls）")

    out = src if overwrite else src.with_name(f"{src.stem}_无底色{src.suffix}")
    buf = io.BytesIO()
    style_stats: dict = {
        "fills_cleared": 0,
        "dxf_fills_cleared": 0,
        "cell_xfs_touched": 0,
    }
    found_styles = False

    with zipfile.ZipFile(src, "r") as zin:
        names = zin.namelist()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for name in names:
                data = zin.read(name)
                if name == "xl/styles.xml":
                    found_styles = True
                    data, style_stats = clear_styles_xml(data)
                info = zipfile.ZipInfo(filename=name)
                info.compress_type = zipfile.ZIP_DEFLATED
                try:
                    old = zin.getinfo(name)
                    info.date_time = old.date_time
                    info.external_attr = old.external_attr
                except Exception:
                    pass
                zout.writestr(info, data)

    if not found_styles:
        raise ValueError("工作簿中未找到 xl/styles.xml，无法处理底色。")
    if (
        style_stats.get("fills_cleared", 0) == 0
        and style_stats.get("dxf_fills_cleared", 0) == 0
    ):
        # 无有色填充也允许写出（幂等）
        pass

    out.write_bytes(buf.getvalue())
    total = int(style_stats.get("fills_cleared", 0)) + int(
        style_stats.get("dxf_fills_cleared", 0)
    )
    stats = {
        **style_stats,
        "__total__": total,
        "有色填充定义已清除": style_stats.get("fills_cleared", 0),
        "条件格式差异底色已清除": style_stats.get("dxf_fills_cleared", 0),
        "受影响的单元格样式引用(约)": style_stats.get("cell_xfs_touched", 0),
    }
    return str(out), stats


def collect_excel_paths(paths: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()

    def add_file(p: Path) -> None:
        if not p.is_file():
            return
        if p.suffix.lower() not in SUPPORTED_SUFFIX:
            return
        if p.stem.endswith("_无底色"):
            return
        key = str(p.resolve())
        if key in seen:
            return
        seen.add(key)
        result.append(str(p))

    for raw in paths:
        s = str(raw).strip().strip('"')
        p = Path(s)
        if not p.exists():
            continue
        if p.is_file():
            add_file(p)
        elif p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file():
                    add_file(child)
                elif child.is_dir():
                    for nested in sorted(child.rglob("*")):
                        if nested.is_file():
                            add_file(nested)
    return result


# ---------------------------------------------------------------------------
# Windows 文件拖放
# ---------------------------------------------------------------------------

def enable_windows_file_drop(widget, callback) -> bool:
    if sys.platform != "win32":
        return False

    import ctypes
    from ctypes import wintypes

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    except Exception as e:
        widget._drop_last_error = str(e)
        return False

    WM_DROPFILES = 563
    GWL_WNDPROC = -4
    is_64 = ctypes.sizeof(ctypes.c_void_p) == 8

    LRESULT = ctypes.c_ssize_t
    LONG_PTR = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    HWND = wintypes.HWND
    UINT = wintypes.UINT

    if is_64:
        GetWindowLong = user32.GetWindowLongPtrW
        SetWindowLong = user32.SetWindowLongPtrW
    else:
        GetWindowLong = user32.GetWindowLongW
        SetWindowLong = user32.SetWindowLongW

    GetWindowLong.argtypes = [HWND, ctypes.c_int]
    GetWindowLong.restype = LONG_PTR
    SetWindowLong.argtypes = [HWND, ctypes.c_int, LONG_PTR]
    SetWindowLong.restype = LONG_PTR

    CallWindowProc = user32.CallWindowProcW
    CallWindowProc.argtypes = [LONG_PTR, HWND, UINT, WPARAM, LPARAM]
    CallWindowProc.restype = LRESULT

    DragAcceptFiles = shell32.DragAcceptFiles
    DragAcceptFiles.argtypes = [HWND, wintypes.BOOL]
    DragAcceptFiles.restype = None

    DragQueryFileW = shell32.DragQueryFileW
    DragQueryFileW.argtypes = [wintypes.HANDLE, UINT, wintypes.LPWSTR, UINT]
    DragQueryFileW.restype = UINT

    DragFinish = shell32.DragFinish
    DragFinish.argtypes = [wintypes.HANDLE]
    DragFinish.restype = None

    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, WPARAM, LPARAM)

    def _parse_drop(hdrop) -> list[str]:
        paths: list[str] = []
        try:
            count = int(DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0))
        except Exception:
            return paths
        buf = ctypes.create_unicode_buffer(32768)
        for i in range(count):
            n = DragQueryFileW(hdrop, i, buf, len(buf))
            if n:
                paths.append(buf.value)
        return paths

    state = {"old_proc": 0, "queue": [], "alive": True}

    def _wndproc(h_wnd, msg, wparam, lparam):
        if int(msg) == WM_DROPFILES and state.get("alive"):
            try:
                paths = _parse_drop(wparam)
                if paths:
                    state["queue"].append(list(paths))
            except Exception:
                pass
            try:
                DragFinish(wparam)
            except Exception:
                pass
            return LRESULT(0)
        old = state.get("old_proc") or 0
        try:
            result = CallWindowProc(old, h_wnd, msg, wparam, lparam)
        except Exception:
            result = 0
        return result

    try:
        widget.update_idletasks()
        widget.update()
    except Exception:
        pass

    candidates: list[int] = []
    try:
        candidates.append(int(widget.winfo_id()))
    except Exception:
        pass
    try:
        frame = widget.wm_frame()
        if isinstance(frame, str) and frame:
            # 0x... hwnd
            candidates.append(int(frame, 16) if frame.lower().startswith("0x") else int(frame))
    except Exception:
        pass

    GA_ROOT = 2
    try:
        root_hwnd = user32.GetAncestor(HWND(candidates[0]), GA_ROOT) if candidates else 0
        if root_hwnd:
            candidates.append(int(root_hwnd))
    except Exception:
        pass

    seen: set[int] = set()
    hwnds: list[int] = []
    for h in candidates:
        try:
            h = int(h)
        except Exception:
            continue
        if h in seen:
            continue
        seen.add(h)
        try:
            if user32.IsWindow(HWND(h)):
                hwnds.append(h)
        except Exception:
            hwnds.append(h)

    new_proc = WNDPROC(_wndproc)
    # 防止被 GC
    widget._drop_wndproc_ref = new_proc
    widget._drop_state = state
    new_ptr = ctypes.cast(new_proc, ctypes.c_void_p).value

    hooked = False
    last_err = ""
    for hwnd in hwnds:
        try:
            old = GetWindowLong(HWND(hwnd), GWL_WNDPROC)
            old_int = int(old) if old else 0
            if not old_int:
                last_err = f"hwnd={hwnd} 无旧窗口过程"
                continue
            state["old_proc"] = old_int
            SetWindowLong(HWND(hwnd), GWL_WNDPROC, LONG_PTR(new_ptr))
            DragAcceptFiles(HWND(hwnd), True)
            widget._drop_hwnd = hwnd
            widget._drop_backend = "native-safe-64" if is_64 else "native-safe-32"
            hooked = True
            break
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"

    if not hooked:
        widget._drop_last_error = last_err or "未能挂接拖放窗口过程"
        return False

    def _poll_queue():
        if not state.get("alive"):
            return
        while state["queue"]:
            paths = state["queue"].pop(0)
            try:
                callback(paths)
            except Exception:
                messagebox.showerror("拖入处理失败", traceback.format_exc())
        try:
            widget.after(80, _poll_queue)
        except Exception:
            pass

    try:
        widget.after(80, _poll_queue)
    except Exception:
        pass

    def _on_destroy(_e=None):
        state["alive"] = False

    try:
        widget.bind("<Destroy>", _on_destroy, add="+")
    except Exception:
        pass

    return True


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

def _resource_path(name: str) -> Path:
    """开发态与 PyInstaller 打包态都能定位资源文件。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parent
    return base / name


class FileRow(Frame):
    """单行文件：序号 + 文件名 + 路径 + 删除。"""

    def __init__(self, master, index: int, path: str, on_remove, alt: bool = False):
        super().__init__(master, bg=C["row_alt"] if alt else C["card"])
        self.path = path
        self.on_remove = on_remove
        p = Path(path)

        left = Frame(self, bg=self["bg"])
        left.pack(side=LEFT, fill=BOTH, expand=True, padx=10, pady=6)

        top = Frame(left, bg=self["bg"])
        top.pack(fill=X)

        Label(
            top,
            text=f"{index:02d}",
            font=FONT["body_b"],
            bg=self["bg"],
            fg=C["primary"],
            width=3,
            anchor="w",
        ).pack(side=LEFT)

        Label(
            top,
            text=p.name,
            font=FONT["name"],
            bg=self["bg"],
            fg=C["text"],
            anchor="w",
        ).pack(side=LEFT, fill=X, expand=True)

        Label(
            left,
            text=str(p.parent),
            font=FONT["path"],
            bg=self["bg"],
            fg=C["muted"],
            anchor="w",
        ).pack(fill=X, pady=(1, 0))

        Button(
            self,
            text="删除",
            command=lambda: self.on_remove(self.path),
            font=FONT["btn_sm"],
            bg=C["danger_soft"],
            fg=C["danger"],
            activebackground=C["danger_hover"],
            activeforeground=C["danger"],
            relief=FLAT,
            padx=10,
            pady=4,
            cursor="hand2",
            bd=0,
        ).pack(side=RIGHT, padx=8, pady=6)


def _fit_golden_window(sw: int, sh: int) -> tuple[int, int, int, int]:
    """按黄金比例计算窗口尺寸，宽高均不超过屏幕的 70%。

    返回 (w, h, min_w, min_h)。
    """
    max_w = max(480, int(sw * SCREEN_MAX_RATIO))
    max_h = max(360, int(sh * SCREEN_MAX_RATIO))

    # 默认以屏宽 55% 为宽，高 = 宽 / φ
    w = int(sw * SCREEN_PREF_RATIO)
    h = int(round(w / PHI))

    # 约束进 70% 框内，始终保持宽:高 ≈ φ:1
    if w > max_w:
        w = max_w
        h = int(round(w / PHI))
    if h > max_h:
        h = max_h
        w = int(round(h * PHI))
        if w > max_w:
            w = max_w
            h = int(round(w / PHI))

    # 最小尺寸：约屏宽 38%（1/φ 附近），仍守黄金比且 ≤ 70%
    min_w = min(max(420, int(sw * 0.38)), w, max_w)
    min_h = min(max(300, int(round(min_w / PHI))), h, max_h)
    return w, h, min_w, min_h


class App:
    def __init__(self, root: Tk, ui_scale: float = 1.0):
        self.root = root
        self.ui_scale = max(1.0, float(ui_scale))
        self.root.title("Excel 底色一键清除工具")

        try:
            sw = int(self.root.winfo_screenwidth())
            sh = int(self.root.winfo_screenheight())
        except Exception:
            sw, sh = 1920, 1080

        w, h, min_w, min_h = _fit_golden_window(sw, sh)
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(min_w, min_h)
        self.root.configure(bg=C["bg"])
        self._set_window_icon()

        self.overwrite_var = BooleanVar(value=False)
        self.auto_run_var = BooleanVar(value=False)
        self.status_var = StringVar(value="就绪：把 Excel 拖进下方区域，列表会立刻显示")
        self.busy = False
        self.file_paths: list[str] = []
        self._file_rows: list[FileRow] = []
        self._drop_flash_job = None

        self._build_ui()
        self._setup_drop()

    def _set_window_icon(self) -> None:
        """设置窗口与任务栏图标。"""
        try:
            ico = _resource_path("assets/logo.ico")
            if ico.is_file():
                self.root.iconbitmap(default=str(ico))
                return
        except Exception:
            pass
        try:
            side = Path(sys.executable).with_name("Excel底色清除工具.ico")
            if side.is_file():
                self.root.iconbitmap(default=str(side))
        except Exception:
            pass

    def _mk_btn(self, parent, text, command, danger: bool = False) -> Button:
        if danger:
            return Button(
                parent,
                text=text,
                command=command,
                font=FONT["btn_sm"],
                bg=C["danger_soft"],
                fg=C["danger"],
                activebackground=C["danger_hover"],
                activeforeground=C["danger"],
                relief=FLAT,
                padx=12,
                pady=6,
                cursor="hand2",
                bd=0,
            )
        return Button(
            parent,
            text=text,
            command=command,
            font=FONT["btn_sm"],
            bg=C["card"],
            fg=C["text"],
            activebackground=C["btn_hover"],
            relief=FLAT,
            padx=12,
            pady=6,
            cursor="hand2",
            bd=0,
            highlightbackground=C["border"],
            highlightthickness=1,
        )

    def _on_canvas_configure(self, event) -> None:
        self.list_canvas.itemconfigure(self._list_window, width=event.width)

    def _on_mousewheel(self, event) -> None:
        try:
            self.list_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except Exception:
            pass

    def _build_ui(self) -> None:
        outer = Frame(self.root, bg=C["bg"])
        outer.pack(fill=BOTH, expand=True, padx=16, pady=12)

        # ---- 标题 ----
        header = Frame(outer, bg=C["bg"])
        header.pack(fill=X, pady=(0, 8))
        Label(
            header,
            text="Excel 底色一键清除工具",
            font=FONT["title"],
            bg=C["bg"],
            fg=C["text"],
        ).pack(anchor="w")
        Label(
            header,
            text="只去掉填充底色 · 字体 / 边框 / 对齐 / 数值 / 公式不动 · 支持批量",
            font=FONT["body"],
            bg=C["bg"],
            fg=C["muted"],
        ).pack(anchor="w", pady=(3, 0))

        # ---- 拖放区（紧凑） ----
        self.drop_frame = Frame(
            outer,
            bg=C["primary_soft"],
            highlightbackground=C["primary"],
            highlightcolor=C["primary"],
            highlightthickness=1,
            bd=0,
        )
        self.drop_frame.pack(fill=X, pady=(0, 8))

        self.drop_title = Label(
            self.drop_frame,
            text="把 Excel 文件拖到这里",
            font=FONT["drop"],
            bg=C["primary_soft"],
            fg=C["primary_dark"],
            pady=8,
        )
        self.drop_title.pack(fill=X)

        self.drop_sub = Label(
            self.drop_frame,
            text="支持多选 / 文件夹 · 拖入后在下方列表显示",
            font=FONT["small"],
            bg=C["primary_soft"],
            fg=C["primary"],
            pady=1,
        )
        self.drop_sub.pack()

        self.drop_hint = Label(
            self.drop_frame,
            text="尚未拖入文件",
            font=FONT["body_b"],
            bg=C["primary_soft"],
            fg=C["success"],
            pady=6,
        )
        self.drop_hint.pack()

        # ---- 选项 ----
        opt = Frame(outer, bg=C["bg"])
        opt.pack(fill=X, pady=(0, 6))
        Checkbutton(
            opt,
            text="拖入后自动开始处理",
            variable=self.auto_run_var,
            font=FONT["body"],
            bg=C["bg"],
            activebackground=C["bg"],
        ).pack(side=LEFT, padx=(0, 14))
        Checkbutton(
            opt,
            text="直接覆盖原文件（危险，默认另存为「_无底色」）",
            variable=self.overwrite_var,
            font=FONT["body"],
            bg=C["bg"],
            activebackground=C["bg"],
            fg=C["danger"],
            activeforeground=C["danger"],
        ).pack(side=LEFT)

        # ---- 文件列表头 ----
        list_hdr = Frame(outer, bg=C["bg"])
        list_hdr.pack(fill=X, pady=(0, 4))
        Label(
            list_hdr,
            text="已拖入 / 待处理文件",
            font=FONT["h2"],
            bg=C["bg"],
            fg=C["text"],
        ).pack(side=LEFT)
        self.count_label = Label(
            list_hdr,
            text="共 0 个",
            font=FONT["body"],
            bg=C["bg"],
            fg=C["muted"],
        )
        self.count_label.pack(side=LEFT, padx=10)
        self.recent_label = Label(
            list_hdr,
            text="",
            font=FONT["small"],
            bg=C["bg"],
            fg=C["success"],
        )
        self.recent_label.pack(side=LEFT, padx=(0, 6))

        # ---- 可滚动列表（约占总高 1/φ 的视觉权重由 expand 分配） ----
        list_box = Frame(
            outer,
            bg=C["card"],
            highlightbackground=C["border"],
            highlightthickness=1,
        )
        list_box.pack(fill=BOTH, expand=True, pady=(0, 6))

        self.list_canvas = Canvas(
            list_box,
            bg=C["card"],
            highlightthickness=0,
            bd=0,
            height=110,
        )
        self.list_scroll = Scrollbar(
            list_box, orient=VERTICAL, command=self.list_canvas.yview
        )
        self.list_inner = Frame(self.list_canvas, bg=C["card"])
        self._list_window = self.list_canvas.create_window(
            (0, 0), window=self.list_inner, anchor="nw"
        )
        self.list_canvas.configure(yscrollcommand=self.list_scroll.set)
        self.list_canvas.pack(side=LEFT, fill=BOTH, expand=True)
        self.list_scroll.pack(side=RIGHT, fill=Y)

        self.list_inner.bind(
            "<Configure>",
            lambda _e: self.list_canvas.configure(
                scrollregion=self.list_canvas.bbox("all")
            ),
        )
        self.list_canvas.bind("<Configure>", self._on_canvas_configure)
        self.list_canvas.bind_all("<MouseWheel>", self._on_mousewheel)

        self.empty_label = Label(
            self.list_inner,
            text="列表为空 · 拖入后显示文件名与路径 · 可点右侧「删除」",
            font=FONT["body"],
            bg=C["card"],
            fg=C["muted"],
            justify="center",
            pady=16,
        )
        self.empty_label.pack(fill=X)

        # ---- 按钮区（单行紧凑） ----
        btn_row1 = Frame(outer, bg=C["bg"])
        btn_row1.pack(fill=X, pady=(2, 6))

        self.run_btn = Button(
            btn_row1,
            text="开始清除底色",
            command=self.start_batch,
            font=FONT["btn"],
            bg=C["primary"],
            fg="white",
            activebackground=C["primary_dark"],
            activeforeground="white",
            relief=FLAT,
            padx=16,
            pady=7,
            cursor="hand2",
            bd=0,
        )
        self.run_btn.pack(side=LEFT)

        self._mk_btn(btn_row1, "添加文件…", self.browse_files).pack(
            side=LEFT, padx=(10, 0)
        )
        self._mk_btn(btn_row1, "添加文件夹…", self.browse_folder).pack(
            side=LEFT, padx=(8, 0)
        )
        self._mk_btn(btn_row1, "清空全部", self.clear_list, danger=True).pack(
            side=LEFT, padx=(8, 0)
        )
        self._mk_btn(btn_row1, "退出", self.root.destroy).pack(side=RIGHT)

        # ---- 状态 ----
        self.status_label = Label(
            outer,
            textvariable=self.status_var,
            font=FONT["body"],
            bg=C["bg"],
            fg=C["success"],
            anchor="w",
        )
        self.status_label.pack(fill=X, pady=(0, 4))

        # ---- 日志（较小，约占 1/φ² 视觉权重） ----
        Label(
            outer,
            text="处理日志",
            font=FONT["h2"],
            bg=C["bg"],
            fg=C["text"],
        ).pack(anchor="w")
        self.log = scrolledtext.ScrolledText(
            outer,
            height=6,
            font=FONT["mono"],
            state=DISABLED,
            wrap="word",
            bg=C["log_bg"],
            fg=C["log_fg"],
            insertbackground=C["log_fg"],
            bd=0,
            highlightthickness=0,
        )
        self.log.pack(fill=BOTH, expand=True, pady=(4, 0))

        self.root.bind("<Control-o>", lambda _e: self.browse_files())
        self.root.bind("<Control-Return>", lambda _e: self.start_batch())
        self.root.bind("<Delete>", lambda _e: self.remove_selected_if_any())

    # ------------------------------------------------------------------ drop
    def _setup_drop(self) -> None:
        def _hook(attempt: int = 1) -> None:
            ok = enable_windows_file_drop(self.root, self._safe_on_drop)
            if ok:
                backend = getattr(self.root, "_drop_backend", "?")
                hwnd = getattr(self.root, "_drop_hwnd", "?")
                self.append_log(f"拖放已就绪（{backend}，窗口 {hwnd}）：可直接把文件拖入。")
                self.status_var.set("拖放可用：把 Excel 拖进蓝色区域即可")
                self.drop_title.configure(
                    text="把 Excel 文件拖到这里", fg=C["primary_dark"]
                )
                self.drop_sub.configure(
                    text="支持多选拖入 · 也可拖入文件夹 · 拖入后会在下方列表中显示文件名与路径"
                )
                return

            err = getattr(self.root, "_drop_last_error", "")
            if attempt < 5:
                self.root.after(300, lambda: _hook(attempt + 1))
                return

            self.append_log("拖放未能启用，请用「添加文件…」。")
            if err:
                self.append_log(f"  原因: {err}")
            self.drop_title.configure(
                text="请点击「添加文件…」选择 Excel", fg=C["warn"]
            )
            self.drop_sub.configure(text="当前环境拖放不可用（可用下方按钮代替）")
            self.status_var.set("拖放不可用，请使用「添加文件…」")

        self.root.after(400, lambda: _hook(1))

    def _safe_on_drop(self, paths: list[str]) -> None:
        try:
            self.on_drop_paths(paths)
        except Exception:
            messagebox.showerror("拖入处理失败", traceback.format_exc())

    def _flash_drop_zone(self, ok: bool) -> None:
        color = C["success"] if ok else C["danger"]
        soft = C["success_soft"] if ok else C["danger_soft"]
        self.drop_frame.configure(
            highlightbackground=color, highlightcolor=color, bg=soft
        )
        self.drop_title.configure(bg=soft)
        self.drop_sub.configure(bg=soft)
        self.drop_hint.configure(bg=soft, fg=color)

        def restore():
            self.drop_frame.configure(
                highlightbackground=C["primary"],
                highlightcolor=C["primary"],
                bg=C["primary_soft"],
            )
            self.drop_title.configure(bg=C["primary_soft"], fg=C["primary_dark"])
            self.drop_sub.configure(bg=C["primary_soft"], fg=C["primary"])
            self.drop_hint.configure(bg=C["primary_soft"])

        if self._drop_flash_job is not None:
            try:
                self.root.after_cancel(self._drop_flash_job)
            except Exception:
                pass
        self._drop_flash_job = self.root.after(700, restore)

    # ------------------------------------------------------------------ list
    def refresh_file_list(self, highlight_paths: list[str] | None = None) -> None:
        for row in self._file_rows:
            row.destroy()
        self._file_rows.clear()
        self.empty_label.pack_forget()

        if not self.file_paths:
            self.empty_label.pack(fill=X)
            self.count_label.configure(text="共 0 个")
            self.drop_hint.configure(text="尚未拖入文件", fg=C["success"])
            return

        self.count_label.configure(text=f"共 {len(self.file_paths)} 个")
        highlight = set(highlight_paths or [])
        for i, path in enumerate(self.file_paths, start=1):
            row = FileRow(
                self.list_inner,
                index=i,
                path=path,
                on_remove=self.remove_one,
                alt=(i % 2 == 0),
            )
            # 轻微高亮刚加入的行
            if path in highlight:
                row.configure(highlightbackground=C["success"], highlightthickness=1)
            row.pack(fill=X, pady=1)
            self._file_rows.append(row)

        names = [Path(p).name for p in (highlight_paths or [])[:3]]
        if names:
            more = len(highlight_paths or []) - len(names)
            tip = "、".join(names)
            if more > 0:
                tip += f" 等 {len(highlight_paths)} 个"
            self.drop_hint.configure(text=f"当前列表：{tip}", fg=C["success"])

        self.list_canvas.yview_moveto(0)
        self.list_canvas.update_idletasks()
        self.list_canvas.configure(scrollregion=self.list_canvas.bbox("all"))

    def add_paths(
        self,
        paths: list[str],
        auto_run: bool | None = None,
        source: str = "",
    ) -> None:
        files = collect_excel_paths(paths)
        if not files:
            self._flash_drop_zone(False)
            self.status_var.set("未识别到 .xlsx / .xlsm 文件")
            self.drop_hint.configure(text="未识别到可用 Excel 文件，请拖入 .xlsx / .xlsm", fg=C["danger"])
            messagebox.showwarning(
                "提示",
                "没有识别到 .xlsx / .xlsm 文件。\n\n"
                "可拖入文件本身，或拖入包含这些文件的文件夹。\n"
                "（已生成的「_无底色」结果文件会自动跳过）",
            )
            return

        existing = {p.lower() for p in self.file_paths}
        added: list[str] = []
        for f in files:
            if f.lower() not in existing:
                self.file_paths.append(f)
                existing.add(f.lower())
                added.append(f)

        if not added:
            self._flash_drop_zone(False)
            self.status_var.set(f"拖入的文件已在列表中（共 {len(self.file_paths)} 个）")
            self.recent_label.configure(text="无新增（重复文件已忽略）")
            return

        self._flash_drop_zone(True)
        self.refresh_file_list(highlight_paths=added)
        name_list = "、".join(Path(p).name for p in added[:5])
        more = len(added) - min(5, len(added))
        if more > 0:
            name_list += f" 等 {len(added)} 个"
        self.status_var.set(
            f"成功：新增 {len(added)} 个，列表共 {len(self.file_paths)} 个"
        )
        self.recent_label.configure(text=f"刚加入：{name_list}")
        self.append_log(f"  文件：")
        for p in added:
            self.append_log(f"    · {Path(p).name}")
            self.append_log(f"      {p}")

        do_auto = self.auto_run_var.get() if auto_run is None else auto_run
        if do_auto and not self.busy:
            self.start_batch()

    def on_drop_paths(self, paths: list[str]) -> None:
        if self.busy:
            self.append_log("正在处理中，已忽略本次拖入。")
            self.status_var.set("正在处理中，请稍后再拖入")
            return
        shown = "、".join(Path(p).name for p in paths[:4])
        more = len(paths) - min(4, len(paths))
        if more > 0:
            shown += f" 等 {len(paths)} 项"
        self.append_log(f"收到拖入（{len(paths)} 项）：{shown}")
        self.status_var.set("已收到拖入，正在识别…")
        self.drop_title.configure(text="把 Excel 文件拖到这里")
        self.add_paths(paths, auto_run=self.auto_run_var.get(), source="拖入")

    def browse_files(self) -> None:
        if self.busy:
            return
        paths = filedialog.askopenfilenames(
            title="选择 Excel 工作簿（可多选）",
            filetypes=[
                ("Excel 工作簿", "*.xlsx *.xlsm"),
                ("所有文件", "*.*"),
            ],
        )
        if paths:
            self.add_paths(list(paths), auto_run=self.auto_run_var.get(), source="添加")

    def browse_folder(self) -> None:
        if self.busy:
            return
        folder = filedialog.askdirectory(title="选择包含 Excel 的文件夹")
        if folder:
            self.add_paths([folder], auto_run=self.auto_run_var.get(), source="扫描文件夹")

    def remove_one(self, path: str) -> None:
        if self.busy:
            messagebox.showinfo("提示", "正在处理中，暂不能删除。")
            return
        before = len(self.file_paths)
        self.file_paths = [p for p in self.file_paths if p != path]
        name = Path(path).name
        self.refresh_file_list()
        self.status_var.set(f"已删除：{name}（剩余 {len(self.file_paths)} 个）")
        self.recent_label.configure(text=f"已删除：{name}", fg=C["danger"])
        self.append_log(f"删除：{name}")
        if before and not self.file_paths:
            self.recent_label.configure(fg=C["muted"])

    def remove_selected_if_any(self) -> None:
        if self.busy or not self.file_paths:
            return
        self.remove_one(self.file_paths[-1])

    def clear_list(self) -> None:
        if self.busy:
            return
        if not self.file_paths:
            return
        if not messagebox.askyesno("清空确认", f"确定清空全部 {len(self.file_paths)} 个文件吗？"):
            return
        self.file_paths.clear()
        self.refresh_file_list()
        self.status_var.set("列表已清空")
        self.recent_label.configure(text="已清空列表", fg=C["muted"])
        self.append_log("已清空列表")

    # ------------------------------------------------------------------ log / batch
    def append_log(self, text: str) -> None:
        self.log.configure(state=NORMAL)
        self.log.insert(END, text + "\n")
        self.log.see(END)
        self.log.configure(state=DISABLED)

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.run_btn.configure(state=DISABLED if busy else NORMAL)
        self.status_var.set("正在处理，请稍候…" if busy else "就绪")

    def start_batch(self) -> None:
        if self.busy:
            return
        if not self.file_paths:
            messagebox.showwarning("提示", "列表为空。请先拖入或添加 Excel 文件。")
            return
        overwrite = self.overwrite_var.get()
        if overwrite:
            ok = messagebox.askyesno(
                "确认覆盖",
                f"将直接修改这 {len(self.file_paths)} 个原文件，不可撤销。\n\n确定继续吗？",
            )
            if not ok:
                return
        paths = list(self.file_paths)
        self.set_busy(True)
        self.append_log(f"开始处理 {len(paths)} 个文件…")
        for i, p in enumerate(paths, start=1):
            self.append_log(f"  队列 {i}: {Path(p).name}")
        self.append_log("--------------------------------------------------------")
        threading.Thread(
            target=self._batch_worker, args=(paths, overwrite), daemon=True
        ).start()

    def _batch_worker(self, paths: list[str], overwrite: bool) -> None:
        ok = 0
        fail = 0
        failed_paths: list[str] = []

        def log_start(n, idx, total):
            self.append_log(f"[{idx}/{total}] 处理：{n}")
            self.status_var.set(f"处理中 {idx}/{total}：{n}")

        for i, path in enumerate(paths, start=1):
            name = Path(path).name
            self.root.after(0, lambda n=name, idx=i, t=len(paths): log_start(n, idx, t))
            try:
                out, stats = clear_workbook_fills(path, overwrite=overwrite)
                total = stats.get("__total__", 0)
                line = f"  ✓ 完成，清除约 {total} 项 → {out}"
                self.root.after(0, lambda d=line: self.append_log(d))
                ok += 1
            except Exception as e:
                fail += 1
                failed_paths.append(path)
                err_detail = f"  ✗ 失败：{e}"
                self.root.after(0, lambda m=err_detail: self.append_log(m))
                self.root.after(0, lambda t=traceback.format_exc(): self.append_log(t))

        def done():
            self.append_log(f"批量完成：成功 {ok} 个，失败 {fail} 个。")
            self.set_busy(False)
            if fail == 0:
                self.file_paths.clear()
                self.refresh_file_list()
                self.status_var.set("完成")
                messagebox.showinfo(
                    "完成",
                    f"全部处理完成。\n\n成功 {ok} 个\n"
                    + ("已覆盖原文件" if overwrite else "已另存为「原文件名_无底色」"),
                )
            else:
                # 失败项留在列表
                self.file_paths = list(failed_paths)
                self.refresh_file_list()
                self.status_var.set(f"部分失败：成功 {ok}，失败 {fail}")
                messagebox.showwarning(
                    "部分失败",
                    f"成功 {ok} 个，失败 {fail} 个。\n"
                    "失败项已留在列表中，可修改后重试。",
                )

        self.root.after(0, done)


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------

def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        # Per-monitor v2
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _install_crash_log() -> None:
    try:
        if getattr(sys, "frozen", False):
            base = Path(sys.executable).resolve().parent
        else:
            base = Path(__file__).resolve().parent
        log_path = base / "底色工具_错误日志.txt"

        def _hook(exc_type, exc, tb):
            try:
                log_path.write_text(
                    "".join(traceback.format_exception(exc_type, exc, tb)),
                    encoding="utf-8",
                )
            except Exception:
                pass
            sys.__excepthook__(exc_type, exc, tb)

        sys.excepthook = _hook
    except Exception:
        pass


def main() -> None:
    _install_crash_log()

    # CLI 模式
    args = [a for a in sys.argv[1:] if a]
    if args and not args[0].startswith("-"):
        overwrite = "--overwrite" in args
        paths = collect_excel_paths([a for a in args if not a.startswith("-")])
        if not paths:
            print("ERROR: 未找到可处理的 .xlsx / .xlsm", file=sys.stderr)
            sys.exit(1)
        code = 0
        for path in paths:
            try:
                out, stats = clear_workbook_fills(path, overwrite=overwrite)
                total = stats.get("__total__", 0)
                print(f"OK  {Path(path).name}  清除约 {total} 项 → {out}")
            except Exception as e:
                code = 1
                print(f"ERROR  {Path(path).name}: {e}", file=sys.stderr)
        sys.exit(code)

    _enable_dpi_awareness()
    root = Tk()
    try:
        dpi = float(root.winfo_fpixels("1i"))
    except Exception:
        dpi = 96.0
    # 按系统 DPI 设置 tk 缩放，不再额外放大，避免界面臃肿
    scale = max(1.0, dpi / 96.0)
    try:
        root.tk.call("tk", "scaling", scale)
    except Exception:
        pass

    App(root, ui_scale=scale)
    root.mainloop()


if __name__ == "__main__":
    main()
