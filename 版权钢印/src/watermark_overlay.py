# -*- coding: utf-8 -*-
"""
页面水印覆盖层（Win32 逐像素透明）。

要求：
- 只在窗口上叠特别浅的斜向文字（华文彩云）
- 鼠标完全穿透，绝不挡操作
- 无整窗半透明阴影块
- 跟随目标窗口移动/缩放
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Optional, Set

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
gdi32 = ctypes.windll.gdi32

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020  # 点击穿透
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
WS_CHILD = 0x40000000

GWL_EXSTYLE = -20
GWL_STYLE = -16
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_HIDEWINDOW = 0x0080
SWP_NOCOPYBITS = 0x0100
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
BI_RGB = 0
DIB_RGB_COLORS = 0
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_TIMER = 0x0113
GA_ROOT = 2
OBJID_WINDOW = 0

# 窗口位置/显示状态事件（用于丝滑跟随，替代固定 sleep 轮询）
EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_SYSTEM_MOVESIZESTART = 0x000A
EVENT_SYSTEM_MOVESIZEEND = 0x000B
EVENT_SYSTEM_MINIMIZESTART = 0x0016
EVENT_SYSTEM_MINIMIZEEND = 0x0017
EVENT_OBJECT_DESTROY = 0x8001
EVENT_OBJECT_SHOW = 0x8002
EVENT_OBJECT_HIDE = 0x8003
EVENT_OBJECT_LOCATIONCHANGE = 0x800B
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
QS_ALLINPUT = 0x04FF
MWMO_INPUTAVAILABLE = 0x0004
# 兜底同步定时器（毫秒）：钩子漏事件时仍能跟上；正常拖动靠钩子即时同步
_SYNC_TIMER_ID = 1
_SYNC_TIMER_MS = 8

try:
    user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
except Exception:
    pass

user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]


def enable_dpi_awareness() -> None:
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


@dataclass
class WatermarkStyle:
    text: str = "版权所有 © weizuo909"
    # 0.16 左右：仔细看可见，又不会喧宾夺主（过低会因预乘 alpha 几乎看不见）
    opacity: float = 0.16
    angle: float = -30.0
    font_size: int = 28
    gap_x: int = 960  # 兼容字段；适中/稠密时作步长下限参考
    gap_y: int = 560
    font_family: str = "微软雅黑"
    key_color: str = "#010203"
    text_color: str = "#C8D0DC"
    max_marks: int = 2  # 稀疏模式：1～2 处
    # sparse=对角稀疏 | medium=弹幕适中 | dense=弹幕稠密交错铺满
    density: str = "sparse"


# ---------------------------------------------------------------------------
# Win32 结构
# ---------------------------------------------------------------------------

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", wintypes.BYTE),
        ("BlendFlags", wintypes.BYTE),
        ("SourceConstantAlpha", wintypes.BYTE),
        ("AlphaFormat", wintypes.BYTE),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


LRESULT = ctypes.c_ssize_t
# 64 位下 WPARAM/LPARAM 必须用指针宽度，否则回调里 DefWindowProc 会 Overflow
if ctypes.sizeof(ctypes.c_void_p) == 8:
    _WPARAM = ctypes.c_uint64
    _LPARAM = ctypes.c_int64
else:
    _WPARAM = wintypes.WPARAM
    _LPARAM = wintypes.LPARAM
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, _WPARAM, _LPARAM)
# SetWinEventHook 回调：位置变化时立即同步覆盖层
WINEVENTPROC = ctypes.WINFUNCTYPE(
    None,
    wintypes.HANDLE,  # hWinEventHook
    wintypes.DWORD,  # event
    wintypes.HWND,  # hwnd
    wintypes.LONG,  # idObject
    wintypes.LONG,  # idChild
    wintypes.DWORD,  # dwEventThread
    wintypes.DWORD,  # dwmsEventTime
)

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, _WPARAM, _LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.UpdateLayeredWindow.argtypes = [
    wintypes.HWND,
    wintypes.HDC,
    ctypes.POINTER(POINT),
    ctypes.POINTER(SIZE),
    wintypes.HDC,
    ctypes.POINTER(POINT),
    wintypes.COLORREF,
    ctypes.POINTER(BLENDFUNCTION),
    wintypes.DWORD,
]
user32.UpdateLayeredWindow.restype = wintypes.BOOL
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.SetWinEventHook.argtypes = [
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HMODULE,
    WINEVENTPROC,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
]
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL
user32.MsgWaitForMultipleObjects.argtypes = [
    wintypes.DWORD,
    ctypes.POINTER(wintypes.HANDLE),
    wintypes.BOOL,
    wintypes.DWORD,
    wintypes.DWORD,
]
user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


# ---------------------------------------------------------------------------
# 进程 / 窗口工具
# ---------------------------------------------------------------------------

class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def list_process_entries() -> list[tuple[int, int, str]]:
    TH32CS_SNAPPROCESS = 0x00000002
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return []
    pe = PROCESSENTRY32W()
    pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
    out: list[tuple[int, int, str]] = []
    try:
        if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                out.append((int(pe.th32ProcessID), int(pe.th32ParentProcessID), pe.szExeFile))
                if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return out


def process_tree_pids(root_pid: int) -> Set[int]:
    entries = list_process_entries()
    pids = {int(root_pid)}
    for _ in range(16):
        added = False
        for pid, ppid, _name in entries:
            if ppid in pids and pid not in pids:
                pids.add(pid)
                added = True
        if not added:
            break
    return pids


def enum_top_level_windows() -> list[int]:
    result: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd):
            result.append(int(hwnd))
        return True

    user32.EnumWindows(callback, 0)
    return result


def get_window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def get_window_text(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value or ""


def get_window_class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value or ""


def get_window_area(hwnd: int) -> int:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0
    return max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)


def get_window_rect(hwnd: int) -> Optional[tuple[int, int, int, int]]:
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)


# 文件管理器 / 壳窗口：标题常等于文件夹名（如「文字批量替换工具」），
# 绝不能当业务主窗去叠水印（Directory Opus / 资源管理器是高频误伤源）。
_SHELL_WINDOW_CLASSES = {
    "IME",
    "MSCTFIME UI",
    "tooltips_class32",
    "Windows.UI.Core.CoreWindow",
    "ZhCopyrightWatermarkOverlay",
    "TkTooltipToplevel",
    "TclNotifier",
    "dopus.lister",
    "dopus.tree",
    "dopus.button",
    "CabinetWClass",
    "ExploreWClass",
    "WorkerW",
    "Progman",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "DV2ControlHost",
    "ApplicationFrameWindow",  # UWP 壳，标题也可能撞名
}


def is_shell_or_system_window(hwnd: int) -> bool:
    """是否为资源管理器 / DOpus / 系统壳等，不能当业务主窗。"""
    cls = get_window_class(hwnd) or ""
    if cls in _SHELL_WINDOW_CLASSES:
        return True
    # Directory Opus 历史/变体类名
    low = cls.lower()
    if low.startswith("dopus.") or low.startswith("dopus"):
        return True
    if low in {"cabinetwclass", "explorewclass"}:
        return True
    return False


def _is_qt_window_class(cls: str) -> bool:
    """Qt5/Qt6 顶层窗类名（含无边框工具窗）。"""
    if not cls:
        return False
    c = cls.lower()
    return (
        c.startswith("qt")
        or "qwindow" in c
        or c.endswith("qwindowicon")
        or c.endswith("qwindowtoolsavebits")
        or c.endswith("qwindowtool")
    )


def _is_candidate_window(hwnd: int) -> bool:
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    try:
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
    except Exception:
        style = user32.GetWindowLongW(hwnd, GWL_STYLE)
    if style & WS_CHILD:
        return False
    if is_shell_or_system_window(hwnd):
        return False
    cls = get_window_class(hwnd)
    # PyInstaller onefile 隐藏引导窗
    if cls in {"PyInstallerOnefileHiddenWindow", "Static"}:
        return False
    if cls.startswith("Chrome_WidgetWin"):
        title = get_window_text(hwnd)
        if not title:
            return False
    area = get_window_area(hwnd)
    # Qt 工具窗/对话框可能略小；非 Qt 仍要求基本面积
    min_area = 80 * 60 if _is_qt_window_class(cls) else 100 * 80
    if area < min_area:
        return False
    return True


def find_main_window(
    pid: int,
    timeout: float = 25.0,
    title_hint: str = "",
    include_children: bool = True,
) -> Optional[int]:
    deadline = time.time() + timeout
    best: Optional[int] = None
    while time.time() < deadline:
        pids = process_tree_pids(pid) if include_children else {pid}
        candidates: list[tuple[int, int, str, str]] = []
        for hwnd in enum_top_level_windows():
            if get_window_pid(hwnd) not in pids:
                continue
            if not _is_candidate_window(hwnd):
                continue
            title = get_window_text(hwnd)
            cls = get_window_class(hwnd)
            area = get_window_area(hwnd)
            candidates.append((area, hwnd, title, cls))

        if candidates:
            # 优先：标题命中 > 有标题的 Qt 大窗 > 面积最大
            candidates.sort(key=lambda x: x[0], reverse=True)
            if title_hint:
                for area, hwnd, title, _cls in candidates:
                    if title_hint in title:
                        return hwnd
            titled_qt = [
                c
                for c in candidates
                if c[2].strip() and _is_qt_window_class(c[3])
            ]
            titled = [c for c in candidates if c[2].strip()]
            pick = (titled_qt or titled or candidates)[0]
            best = pick[1]
            # Qt 窗面积阈值略降：工具对话框常见 ~900x600
            threshold = 180 * 140 if _is_qt_window_class(pick[3]) else 220 * 160
            if pick[0] >= threshold:
                return best
        time.sleep(0.12)
    return best


def process_tree_alive(root_pid: int) -> bool:
    for p in process_tree_pids(root_pid):
        h = kernel32.OpenProcess(0x1000, False, p)
        if h:
            kernel32.CloseHandle(h)
            return True
    return False


# ---------------------------------------------------------------------------
# PIL 渲染（完全透明底 + 稀疏浅字）
# ---------------------------------------------------------------------------

def _font_file_candidates(family: str) -> list[str]:
    """按字体族名解析 Windows 字体文件路径（优先微软雅黑）。"""
    fam = (family or "").strip().lower().replace(" ", "")
    # 常见中文名 / 英文名
    yahei = fam in {"", "微软雅黑", "microsoftyahei", "microsoftyaheiui", "yahei", "msyh"}
    if yahei or "雅黑" in (family or ""):
        return [
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\msyhbd.ttc",
            r"C:\Windows\Fonts\msyhl.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\simsun.ttc",
        ]
    if "彩云" in (family or "") or "caiyun" in fam:
        return [
            r"C:\Windows\Fonts\STCAIYUN.TTF",
            r"C:\Windows\Fonts\stcaiyun.ttf",
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simhei.ttf",
        ]
    if "黑体" in (family or "") or "simhei" in fam or fam == "heiti":
        return [
            r"C:\Windows\Fonts\simhei.ttf",
            r"C:\Windows\Fonts\msyh.ttc",
            r"C:\Windows\Fonts\simsun.ttc",
        ]
    # 默认仍回落微软雅黑
    return [
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
    ]


def _load_font(size: int, family: str = "微软雅黑"):
    from PIL import ImageFont

    size = max(10, min(120, int(size)))
    for p in _font_file_candidates(family):
        try:
            # .ttc 可能多 face；index=0 为常规
            return ImageFont.truetype(p, size, index=0)
        except Exception:
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _normalize_density(value: object) -> str:
    if value is None:
        return "sparse"
    s = str(value).strip().lower()
    table = {
        "sparse": "sparse",
        "low": "sparse",
        "稀": "sparse",
        "稀疏": "sparse",
        "medium": "medium",
        "mid": "medium",
        "normal": "medium",
        "适中": "medium",
        "中等": "medium",
        "dense": "dense",
        "high": "dense",
        "稠密": "dense",
        "密集": "dense",
        "密": "dense",
    }
    if s in table:
        return table[s]
    raw = str(value).strip()
    if raw in ("稀疏", "适中", "稠密"):
        return {"稀疏": "sparse", "适中": "medium", "稠密": "dense"}[raw]
    return "sparse"


def _sparse_positions(
    w: int,
    h: int,
    max_marks: int = 2,
    angle: float = -30.0,
) -> list[tuple[float, float]]:
    """
    稀疏锚点（相对窗口宽高）。

    长斜向文案会沿文字方向拉成一条「斜带」。若锚点也落在同一对角上，
    两条斜带会在中部对冲重叠。因此锚点取垂直于文字方向的对角，并尽量靠窗缘。
    """
    n = max(1, min(3, int(max_marks or 2)))
    area = max(1, int(w) * int(h))
    # 小窗只放 1 处；中等窗最多 2 处（长文案在窄窗极易重叠）
    if area < 560 * 360:
        n = 1
    elif area < 1100 * 700:
        n = min(n, 2)
    if n == 1:
        return [(0.50, 0.50)]

    # 注意：0.0 是合法水平角，不能用 `angle or ...`（0 会被当成假值）
    try:
        a = float(0.0 if angle is None else angle)
    except (TypeError, ValueError):
        a = 0.0
    # 水平：上下拉开
    if abs(a) < 8:
        if n == 2:
            return [(0.50, 0.18), (0.50, 0.82)]
        return [(0.22, 0.16), (0.78, 0.16), (0.50, 0.86)]
    # 左斜（默认 -30°，文字沿 \）：锚点走 / 对角，避免斜带对冲
    if a < 0:
        if n == 2:
            return [(0.82, 0.16), (0.18, 0.84)]
        return [(0.84, 0.14), (0.16, 0.48), (0.80, 0.88)]
    # 右斜（+30°，文字沿 /）：锚点走 \ 对角
    if n == 2:
        return [(0.18, 0.16), (0.82, 0.84)]
    return [(0.16, 0.14), (0.84, 0.48), (0.20, 0.88)]


def _danmaku_positions(
    width: int,
    height: int,
    text_w: int,
    font_size: int,
    density: str = "dense",
) -> list[tuple[int, int]]:
    """
    B站弹幕式铺点（像素中心坐标）。

    关键：步长按「未旋转文案宽 + 字号」估算，绝不用旋转后巨大外接矩形，
    否则稠密档会只剩 1～2 条。奇数行半步错位，形成弹幕网。
    """
    dens = _normalize_density(density)
    tw = max(48, int(text_w))
    fs = max(12, int(font_size))
    if dens == "medium":
        # 适中：约半屏多条，行距约 2.6 字高
        step_x = max(int(tw * 0.72), 140)
        step_y = max(int(fs * 2.6), 52)
        max_marks = 100
    else:
        # 稠密：明显多条交错，可轻微叠字（像满屏弹幕）
        step_x = max(int(tw * 0.48), 90)
        step_y = max(int(fs * 1.75), 36)
        max_marks = 220

    positions: list[tuple[int, int]] = []
    row = 0
    y = int(step_y * 0.35)
    while y < height + step_y:
        x_off = (step_x // 2) if (row % 2) else 0
        x = int(step_x * 0.15) + x_off
        while x < width + step_x // 2:
            positions.append((int(x), int(y)))
            if len(positions) >= max_marks:
                return positions
            x += step_x
        y += step_y
        row += 1
        if row > 120:
            break
    return positions


def _mark_centers(
    width: int,
    height: int,
    style: "WatermarkStyle",
    text_w: int,
    font_size: int,
    angle: float,
) -> list[tuple[int, int]]:
    """按密度返回水印中心点（像素）。"""
    dens = _normalize_density(getattr(style, "density", "sparse"))
    if dens == "sparse":
        pts: list[tuple[int, int]] = []
        for fx, fy in _sparse_positions(
            width,
            height,
            getattr(style, "max_marks", 2),
            angle=angle,
        ):
            pts.append((int(width * fx), int(height * fy)))
        return pts
    return _danmaku_positions(
        width,
        height,
        text_w=text_w,
        font_size=font_size,
        density=dens,
    )


def _crop_alpha(img):
    """裁掉全透明边，避免旋转 expand 后巨型空白瓦片。"""
    try:
        bb = img.getbbox()
        if bb:
            return img.crop(bb)
    except Exception:
        pass
    return img


def _build_text_tile(text: str, font, fill, angle: float):
    """画紧致文字瓦片并旋转，再裁透明边。"""
    from PIL import Image, ImageDraw

    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8), (0, 0, 0, 0)))
    try:
        bbox = probe.textbbox((0, 0), text, font=font)
        tw = max(8, bbox[2] - bbox[0] + 4)
        th = max(8, bbox[3] - bbox[1] + 4)
        ox, oy = -bbox[0] + 2, -bbox[1] + 2
    except Exception:
        tw = max(80, len(text) * 16)
        th = 28
        ox, oy = 2, 2

    # 留少量边，旋转时不切字
    m = 6
    tile = Image.new("RGBA", (tw + m * 2, th + m * 2), (0, 0, 0, 0))
    ImageDraw.Draw(tile).text((m + ox, m + oy), text, font=font, fill=fill)

    if abs(float(angle)) < 0.01:
        return _crop_alpha(tile), tw, th

    try:
        rot = tile.rotate(
            float(angle),
            resample=Image.Resampling.BICUBIC,
            expand=True,
            fillcolor=(0, 0, 0, 0),
        )
    except Exception:
        rot = tile.rotate(float(angle), expand=True, fillcolor=(0, 0, 0, 0))
    return _crop_alpha(rot), tw, th


def _paste_rgba(dst, src, x: int, y: int) -> None:
    """允许负坐标的安全 alpha 粘贴。"""
    if src.width <= 0 or src.height <= 0:
        return
    dx, dy = int(x), int(y)
    sx0 = max(0, -dx)
    sy0 = max(0, -dy)
    dx0 = max(0, dx)
    dy0 = max(0, dy)
    sx1 = min(src.width, dst.width - dx0 + sx0)
    sy1 = min(src.height, dst.height - dy0 + sy0)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    crop = src.crop((sx0, sy0, sx1, sy1))
    dst.alpha_composite(crop, dest=(dx0, dy0))


def render_watermark_rgba(width: int, height: int, style: WatermarkStyle):
    """生成带逐像素 alpha 的 RGBA 图：背景全透明，仅文字有淡 alpha。"""
    from PIL import Image

    width, height = max(32, int(width)), max(32, int(height))
    base = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    font = _load_font(style.font_size, getattr(style, "font_family", None) or "微软雅黑")
    text = (style.text or "").strip() or " "
    # 透明度可自由调节：0.02 极淡 ～ 0.70 较明显
    op = max(0.02, min(0.70, float(style.opacity)))
    # 字本身 alpha 与 opacity 近似线性，雅黑比彩云更实，略压低倍率
    alpha = max(18, min(200, int(255 * op * 1.85)))
    fill = (210, 215, 220, alpha)

    # 0° = 真正水平；切勿写成 `x or -30`，否则 0 会被当成假值变成 -30
    _ang = getattr(style, "angle", -30.0)
    try:
        base_angle = float(-30.0 if _ang is None else _ang)
    except (TypeError, ValueError):
        base_angle = -30.0

    dens = _normalize_density(getattr(style, "density", "sparse"))
    font_size = max(10, int(getattr(style, "font_size", 28) or 28))

    # 主角度瓦片
    rot, text_w, _text_h = _build_text_tile(text, font, fill, base_angle)
    centers = _mark_centers(width, height, style, text_w, font_size, base_angle)

    # 稠密/适中：多角度轻微变化（像弹幕不完全同向），稀疏保持单一方向
    angle_variants: list[float] = [base_angle]
    tiles_by_angle = {base_angle: rot}
    if dens in ("medium", "dense") and abs(base_angle) > 0.5:
        # 相对主方向 ±8° / ±16°，形成轻微层次
        for da in (-16.0, -8.0, 8.0, 16.0):
            a = base_angle + da
            angle_variants.append(a)
            t, _, _ = _build_text_tile(text, font, fill, a)
            tiles_by_angle[a] = t
    elif dens in ("medium", "dense") and abs(base_angle) <= 0.5:
        # 水平主方向时加轻微斜向变化
        for a in (-12.0, -6.0, 6.0, 12.0):
            angle_variants.append(a)
            t, _, _ = _build_text_tile(text, font, fill, a)
            tiles_by_angle[a] = t

    for i, (cx, cy) in enumerate(centers):
        ang = angle_variants[i % len(angle_variants)] if dens != "sparse" else base_angle
        tile = tiles_by_angle.get(ang) or rot
        px = int(cx - tile.width / 2)
        py = int(cy - tile.height / 2)
        _paste_rgba(base, tile, px, py)

    return base


def render_watermark_image(width: int, height: int, style: WatermarkStyle):
    """管理界面预览：深色底 + 浅印。"""
    from PIL import Image

    bg = Image.new("RGBA", (max(32, width), max(32, height)), (11, 18, 32, 255))
    wm = render_watermark_rgba(width, height, style)
    return Image.alpha_composite(bg, wm)


# ---------------------------------------------------------------------------
# Win32 UpdateLayeredWindow 覆盖层（点击穿透）
# ---------------------------------------------------------------------------

_CLASS_NAME = "ZhCopyrightWatermarkOverlay"
_wndproc_ref = None  # 防止 GC
_class_atom = None


def _default_wndproc(hwnd, msg, wparam, lparam):
    # WM_CLOSE：在创建线程内真正销毁，配合 stop()/_request_shutdown 的 PostMessage
    if msg == WM_CLOSE:
        try:
            user32.DestroyWindow(hwnd)
        except Exception:
            pass
        return 0
    if msg == WM_DESTROY:
        return 0
    try:
        return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam) or 0)
    except Exception:
        return 0


def _ensure_window_class() -> None:
    global _class_atom, _wndproc_ref
    if _class_atom:
        return
    _wndproc_ref = WNDPROC(_default_wndproc)
    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.style = 0
    wc.lpfnWndProc = _wndproc_ref
    wc.cbClsExtra = 0
    wc.cbWndExtra = 0
    wc.hInstance = hinst
    wc.hIcon = None
    wc.hCursor = None
    wc.hbrBackground = None
    wc.lpszMenuName = None
    wc.lpszClassName = _CLASS_NAME
    atom = user32.RegisterClassW(ctypes.byref(wc))
    if not atom:
        err = kernel32.GetLastError()
        if err != 1410:  # ERROR_CLASS_ALREADY_EXISTS
            raise OSError(f"RegisterClassW failed: {err}")
    _class_atom = atom or 1


def _rgba_to_premul_bgra_bottomup(img) -> bytes:
    """
    PIL RGBA → UpdateLayeredWindow 需要的 BGRA 预乘 alpha，且 DIB 自下而上。
    未预乘时 Windows 会把水印画成「完全看不见」。
    """
    w, h = img.size
    try:
        import numpy as np

        arr = np.asarray(img, dtype=np.uint8)
        if arr.ndim != 3 or arr.shape[2] != 4:
            raise ValueError("need RGBA")
        a = arr[:, :, 3].astype(np.uint16)
        r = (arr[:, :, 0].astype(np.uint16) * a // 255).astype(np.uint8)
        g = (arr[:, :, 1].astype(np.uint16) * a // 255).astype(np.uint8)
        b = (arr[:, :, 2].astype(np.uint16) * a // 255).astype(np.uint8)
        aa = arr[:, :, 3]
        bgra = np.dstack([b, g, r, aa])
        bgra = np.flipud(bgra)
        return bgra.tobytes()
    except Exception:
        raw = img.tobytes()  # RGBA top-down
        out = bytearray(w * h * 4)
        for y in range(h):
            dst_y = h - 1 - y
            for x in range(w):
                i = (y * w + x) * 4
                r, g, b, a = raw[i], raw[i + 1], raw[i + 2], raw[i + 3]
                if a:
                    r = (r * a) // 255
                    g = (g * a) // 255
                    b = (b * a) // 255
                j = (dst_y * w + x) * 4
                out[j] = b
                out[j + 1] = g
                out[j + 2] = r
                out[j + 3] = a
        return bytes(out)


def _update_layered_window(hwnd: int, img, x: int, y: int) -> bool:
    """把 RGBA 图刷到分层窗口（逐像素预乘 alpha）。"""
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    w, h = img.size
    if w < 1 or h < 1:
        return False

    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = h  # bottom-up
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    bits = ctypes.c_void_p()
    hdc_screen = user32.GetDC(0)
    if not hdc_screen:
        return False
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateDIBSection(
        hdc_screen,
        ctypes.byref(bmi),
        DIB_RGB_COLORS,
        ctypes.byref(bits),
        None,
        0,
    )
    if not hbmp or not bits:
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)
        return False

    try:
        data = _rgba_to_premul_bgra_bottomup(img)
        expected = w * h * 4
        if len(data) != expected:
            return False
        ctypes.memmove(bits, data, expected)

        old = gdi32.SelectObject(hdc_mem, hbmp)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        pt_dst = POINT(int(x), int(y))
        size = SIZE(int(w), int(h))
        pt_src = POINT(0, 0)

        ok = user32.UpdateLayeredWindow(
            hwnd,
            hdc_screen,
            ctypes.byref(pt_dst),
            ctypes.byref(size),
            hdc_mem,
            ctypes.byref(pt_src),
            0,
            ctypes.byref(blend),
            ULW_ALPHA,
        )
        gdi32.SelectObject(hdc_mem, old)
        if ok:
            # 分层窗也要显式 Show，否则 IsWindowVisible=0、用户看不到
            user32.ShowWindow(hwnd, 8)  # SW_SHOWNA
        return bool(ok)
    finally:
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(0, hdc_screen)


class WatermarkOverlay:
    """
    Win32 分层水印：
    - WS_EX_LAYERED + UpdateLayeredWindow（真透明，无阴影块）
    - WS_EX_TRANSPARENT（点击穿透，不挡操作）
    - WS_EX_NOACTIVATE（不抢焦点）
    - SetWinEventHook 监听目标窗口 LOCATIONCHANGE，拖动时即时跟随（接近进程内水印）
    - 尺寸不变时只 SetWindowPos 搬位置，不重绘 PIL 位图
    """

    def __init__(self, style: Optional[WatermarkStyle] = None):
        self.style = style or WatermarkStyle()
        self._target: Optional[int] = None
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._hwnd: Optional[int] = None
        self._last_geom: Optional[tuple[int, int, int, int]] = None
        self._last_size: tuple[int, int] = (0, 0)
        self._hooks: list = []
        self._winevent_proc = None  # 防 GC
        self._zorder_tick = 0
        self._hidden = False

    def attach(self, target_hwnd: int) -> None:
        if self._running:
            self.stop()
        self._target = int(target_hwnd)
        self._running = True
        self._thread = threading.Thread(target=self._run, name="ZhWatermark", daemon=True)
        self._thread.start()

    def _hide_overlay_hwnd(self) -> None:
        """
        立刻隐藏覆盖层（任意线程可调）。
        用户关主窗后必须马上看不见钢印；真正 Destroy 交给创建线程。
        """
        hwnd = self._hwnd
        if not hwnd:
            self._hidden = True
            return
        try:
            if user32.IsWindow(hwnd):
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
        except Exception:
            pass
        self._hidden = True

    def _destroy_overlay_hwnd(self) -> None:
        """
        销毁覆盖层窗口。应在创建该窗口的线程内调用（_run finally）。
        其它线程请用 _hide_overlay_hwnd + 置 _running=False + PostMessage。
        """
        hwnd = self._hwnd
        self._hwnd = None
        self._last_geom = None
        self._last_size = (0, 0)
        self._hidden = True
        if not hwnd:
            return
        try:
            if user32.IsWindow(hwnd):
                try:
                    user32.ShowWindow(hwnd, 0)
                except Exception:
                    pass
                try:
                    user32.DestroyWindow(hwnd)
                except Exception:
                    try:
                        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                    except Exception:
                        pass
        except Exception:
            pass

    def _request_shutdown(self) -> None:
        """任意线程：立刻藏水印并请求覆盖层线程退出。"""
        self._running = False
        self._hide_overlay_hwnd()
        hwnd = self._hwnd
        if hwnd:
            try:
                if user32.IsWindow(hwnd):
                    user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass

    def stop(self) -> None:
        """停止覆盖层：先藏后等创建线程销毁，避免跨线程 DestroyWindow 失败导致残留。"""
        self._request_shutdown()
        if self._thread and self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.5)
        # 线程已结束仍可能残留句柄：创建线程 finally 应已销毁；再兜底一次
        if self._hwnd:
            self._destroy_overlay_hwnd()
        try:
            self._uninstall_hooks()
        except Exception:
            pass
        self._thread = None
        self._winevent_proc = None
        self._hidden = False

    def _create_overlay_window(self) -> int:
        _ensure_window_class()
        hinst = kernel32.GetModuleHandleW(None)
        # 关键：LAYERED + TRANSPARENT + NOACTIVATE + TOOLWINDOW
        ex = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        hwnd = user32.CreateWindowExW(
            ex,
            _CLASS_NAME,
            "ZhStampWM",
            WS_POPUP,
            0,
            0,
            32,
            32,
            None,  # 不设 owner，避免影响目标窗口行为
            None,
            hinst,
            None,
        )
        if not hwnd:
            raise OSError(f"CreateWindowEx failed: {kernel32.GetLastError()}")
        # 再次强制穿透样式（防系统改写）
        try:
            cur = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongPtrW(
                hwnd,
                GWL_EXSTYLE,
                cur | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            )
        except Exception:
            cur = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                cur | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW,
            )
        return int(hwnd)

    def _is_target_related(self, hwnd: int) -> bool:
        """判断事件窗口是否属于当前跟踪目标（自身或子控件冒泡的根窗）。"""
        target = self._target
        if not target or not hwnd:
            return False
        hwnd = int(hwnd)
        if hwnd == target:
            return True
        try:
            root = int(user32.GetAncestor(hwnd, GA_ROOT) or 0)
            if root == target:
                return True
        except Exception:
            pass
        return False

    def _move_overlay_only(self, hwnd: int, left: int, top: int, reassert_topmost: bool = False) -> None:
        """
        仅搬位置，不重绘位图 —— 拖动时走这条路径才丝滑。

        分层窗优先 UpdateLayeredWindow(pptDst, hdcSrc=NULL) 复用当前位图改坐标，
        比整图 PIL 重绘 + 重建 DIB 快几个数量级；失败再退回 SetWindowPos。
        """
        pt_dst = POINT(int(left), int(top))
        ok = user32.UpdateLayeredWindow(
            hwnd,
            None,
            ctypes.byref(pt_dst),
            None,
            None,
            None,
            0,
            None,
            0,
        )
        if not ok:
            flags = SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
            if reassert_topmost:
                user32.SetWindowPos(hwnd, HWND_TOPMOST, left, top, 0, 0, flags)
            else:
                user32.SetWindowPos(hwnd, 0, left, top, 0, 0, flags | SWP_NOZORDER)
            return
        if reassert_topmost:
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                0,
                0,
                0,
                0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
            )

    def _paint(self, hwnd: int, left: int, top: int, width: int, height: int, force: bool = False) -> None:
        size = (width, height)
        geom = (left, top, width, height)

        # 完全没变
        if not force and self._last_geom == geom and size == self._last_size:
            return

        # 尺寸未变：只搬位置（旧逻辑误判导致每次拖动都整图重绘，卡顿主因）
        if not force and size == self._last_size and self._last_size != (0, 0):
            self._zorder_tick += 1
            # 约每 30 次位置同步重申一次 TOPMOST，避免被别的置顶窗盖住
            self._move_overlay_only(hwnd, left, top, reassert_topmost=(self._zorder_tick % 30 == 0))
            self._last_geom = geom
            return

        img = render_watermark_rgba(width, height, self.style)
        if _update_layered_window(hwnd, img, left, top):
            self._last_size = size
            self._last_geom = geom
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                left,
                top,
                width,
                height,
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
        else:
            user32.SetWindowPos(
                hwnd,
                HWND_TOPMOST,
                left,
                top,
                width,
                height,
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
            self._last_size = size
            self._last_geom = geom

    def _sync_to_target(self, force: bool = False) -> bool:
        """把覆盖层对齐到目标窗口；目标无效返回 False（调用方应结束覆盖层）。"""
        target = self._target
        hwnd = self._hwnd
        if not target or not hwnd:
            return False
        if not user32.IsWindow(target):
            # 主窗已销毁：立刻藏掉水印，避免残留在桌面上
            try:
                if user32.IsWindow(hwnd):
                    user32.ShowWindow(hwnd, 0)
            except Exception:
                pass
            self._hidden = True
            return False
        if not user32.IsWindow(hwnd):
            return False

        # 最小化：隐藏水印（仍保持跟踪，恢复后可再显示）
        if user32.IsIconic(target):
            if not self._hidden:
                user32.ShowWindow(hwnd, 0)  # SW_HIDE
                self._hidden = True
            return True

        # 关闭过程中常先变成不可见但仍 IsWindow=1：也立刻隐藏，避免“窗没了印还在”
        if not user32.IsWindowVisible(target):
            if not self._hidden:
                user32.ShowWindow(hwnd, 0)
                self._hidden = True
            return True

        rect = get_window_rect(target)
        if not rect:
            return True
        l, t, r, b = rect
        w, h = max(32, r - l), max(32, b - t)
        # 退化成任务栏按钮尺寸时，视为已最小化/关闭中
        if w < 80 or h < 60:
            if not self._hidden:
                user32.ShowWindow(hwnd, 0)
                self._hidden = True
            return True
        try:
            if self._hidden:
                self._hidden = False
                force = True
            self._paint(hwnd, l, t, w, h, force=force)
        except Exception:
            pass
        return True

    def _install_hooks(self, target: int) -> None:
        """安装进程级 WinEvent 钩子：位置变化立刻同步，无需 50ms 轮询。"""
        self._hooks = []
        try:
            pid = get_window_pid(target)
        except Exception:
            pid = 0

        def _on_event(_hook, event, hwnd, id_object, _id_child, _tid, _time):
            if not self._running:
                return
            # LOCATIONCHANGE 噪声多：仅接受窗口对象，或 hwnd 就是目标顶层窗
            if event == EVENT_OBJECT_LOCATIONCHANGE:
                if id_object not in (OBJID_WINDOW, 0):
                    if not hwnd or int(hwnd) != self._target:
                        return
            if hwnd and not self._is_target_related(int(hwnd)):
                # 系统事件偶发 hwnd=0，仍做一次轻量同步
                if hwnd:
                    return
            # 主窗销毁：立刻藏水印并结束跟踪（Destroy 由 _run 线程执行）
            if event == EVENT_OBJECT_DESTROY and hwnd and int(hwnd) == self._target:
                self._request_shutdown()
                return
            # 主窗 HIDE（关闭动画/先隐后毁）：先藏水印
            if event == EVENT_OBJECT_HIDE and hwnd and int(hwnd) == self._target:
                self._hide_overlay_hwnd()
                if not user32.IsWindow(self._target):
                    self._request_shutdown()
                return
            # 位置/显示变化：立即对齐（与系统绘制同一拍）
            try:
                if not self._sync_to_target(force=False):
                    self._request_shutdown()
            except Exception:
                pass

        # 必须挂在实例上，防止 ctypes 回调被 GC
        self._winevent_proc = WINEVENTPROC(_on_event)
        flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS

        # 1) 位置/尺寸变化 —— 拖动丝滑的关键
        h1 = user32.SetWinEventHook(
            EVENT_OBJECT_LOCATIONCHANGE,
            EVENT_OBJECT_LOCATIONCHANGE,
            None,
            self._winevent_proc,
            pid,
            0,
            flags,
        )
        if h1:
            self._hooks.append(h1)

        # 2) 显示/隐藏/最小化/拖动起止
        h2 = user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND,
            EVENT_SYSTEM_MINIMIZEEND,
            None,
            self._winevent_proc,
            pid,
            0,
            flags,
        )
        if h2:
            self._hooks.append(h2)

        # 3) SHOW/HIDE/DESTROY
        h3 = user32.SetWinEventHook(
            EVENT_OBJECT_DESTROY,
            EVENT_OBJECT_HIDE,
            None,
            self._winevent_proc,
            pid,
            0,
            flags,
        )
        if h3:
            self._hooks.append(h3)

        # 进程过滤失败时退回全局钩子（仍 OUTOFCONTEXT）
        if not self._hooks:
            h = user32.SetWinEventHook(
                EVENT_OBJECT_LOCATIONCHANGE,
                EVENT_OBJECT_LOCATIONCHANGE,
                None,
                self._winevent_proc,
                0,
                0,
                flags,
            )
            if h:
                self._hooks.append(h)

    def _uninstall_hooks(self) -> None:
        for h in self._hooks:
            try:
                user32.UnhookWinEvent(h)
            except Exception:
                pass
        self._hooks = []

    def _pump_messages(self) -> None:
        msg = wintypes.MSG()
        while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _run(self) -> None:
        target = self._target
        if not target:
            return
        try:
            hwnd = self._create_overlay_window()
            self._hwnd = hwnd
        except Exception:
            self._running = False
            return

        try:
            self._install_hooks(target)
            # 首帧强制绘制
            self._sync_to_target(force=True)
            # 轻量定时器兜底（钩子在部分环境会丢事件）；主路径仍是 WinEvent 即时同步
            try:
                user32.SetTimer(hwnd, _SYNC_TIMER_ID, _SYNC_TIMER_MS, None)
            except Exception:
                pass

            msg = wintypes.MSG()
            while self._running:
                if not target or not user32.IsWindow(target):
                    break

                # 等待消息（含 WinEvent 回调投递），超时后兜底 sync
                # timeout 很短：有事件立刻醒，无事件最多卡住数毫秒
                user32.MsgWaitForMultipleObjects(0, None, False, 4, QS_ALLINPUT)
                self._pump_messages()

                # 兜底：即使钩子正常，也做轻量对齐（_paint 会短路完全相同的几何）
                if not self._sync_to_target(force=False):
                    break
        finally:
            try:
                if self._hwnd and user32.IsWindow(self._hwnd):
                    user32.KillTimer(self._hwnd, _SYNC_TIMER_ID)
            except Exception:
                pass
            self._uninstall_hooks()
            # 确保退出时覆盖层一定消失（主窗已关仍残留的根因）
            self._destroy_overlay_hwnd()
            self._running = False
            self._winevent_proc = None
