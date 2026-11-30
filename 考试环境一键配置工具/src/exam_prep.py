# -*- coding: utf-8 -*-
"""
考试环境一键配置工具
- 检测：内存 ≥15.8GB、网卡 Wi‑Fi 6+、链路速率 ≥100Mbps
- 清理：关闭无关后台程序
- 保护：强制保留微信输入法（wetype）及相关输入法组件
- 启动：用 Google Chrome 打开答题页面
"""

from __future__ import annotations

import ctypes
import os
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Callable
try:
    import tkinter as tk
    from tkinter import messagebox, ttk
except ImportError as exc:  # pragma: no cover
    raise SystemExit("需要 tkinter 支持") from exc


EXAM_URL = "https://www.tianyangtax.com/custom/competition/system/cctaaAIjs"
MIN_RAM_GB = 15.8
MIN_LINK_MBPS = 100
# 考试页连通性/延迟阈值
EXAM_PROBE_SAMPLES = 3
EXAM_PROBE_TIMEOUT = 5.0
EXAM_AVG_OK_MS = 1200.0       # 平均延迟 ≤ 此值视为良好
EXAM_AVG_WARN_MS = 2500.0     # 超过则偏慢
EXAM_JITTER_OK_MS = 500.0     # 标准差（抖动）
EXAM_MIN_SUCCESS_RATE = 0.8   # 成功率
APP_TITLE = "考试环境一键配置工具"
APP_VERSION = "1.1.1"

# 必须保护：系统关键 + 输入法 + 本工具 + 浏览器（考试用）
PROTECTED_PROCESS_EXACT = {
    # Windows 关键
    "system",
    "smss",
    "csrss",
    "wininit",
    "winlogon",
    "services",
    "lsass",
    "svchost",
    "fontdrvhost",
    "dwm",
    "explorer",
    "sihost",
    "taskhostw",
    "runtimebroker",
    "shellexperiencehost",
    "startmenuexperiencehost",
    "searchhost",
    "searchapp",
    "textinputhost",
    "ctfmon",
    "chsime",
    "conhost",
    "dllhost",
    "wmiadap",
    "wmiprvse",
    "spoolsv",
    "securityhealthservice",
    "securityhealthsystray",
    "msmpeng",
    "nissrv",
    "smartscreen",
    "audiodg",
    "searchindexer",
    "applicationframehost",
    "systemsettings",
    "systemsettingsbroker",
    "lockapp",
    "logonui",
    "registry",
    "memory compression",
    "idle",
    "secure system",
    "powershell",
    "pwsh",
    "cmd",
    "python",
    "pythonw",
    "py",
    "exam_prep",
    "考试环境一键配置工具",
    # Chrome 考试
    "chrome",
    "googlecrashhandler",
    "googlecrashhandler64",
    # 微信输入法 wetype
    "wetype_server",
    "wetype_service",
    "wetype_renderer",
    "wetype_update",
    "wetype",
}

PROTECTED_PREFIXES = (
    "wetype",
    "wechatime",
    "weixinime",
    # 注意：不要保护 edgewebview——IMA/管家常用；输入法靠 wetype 前缀保护
)

# 安全软件 / 管家相关 Windows 服务（尝试停止，需管理员）
TARGET_SERVICE_NAMES = (
    # 360
    "360rp",
    "360sd",
    "360Safe",
    "360AntiHacker",
    "360Box64",
    "360FaultProc64",
    "ZhuDongFangYu",
    "LiveUpdate360",
    # 腾讯电脑管家
    "QQPCTray",
    "QQPCRTP",
    "QQPCMgr",
    "QQPCNetFlow",
    "QQPCRealTimeSpeedup",
    "QQPCTRV",
    "QQPCUpdate",
    "QMPersonalCenter",
    # 其它常见
    "wsctrlsvc",  # 火绒
    "kxescore",
    "KingsoftProtect",
)

# 进程名包含以下片段则强制清理（仍受保护名单约束）
FORCE_CLOSE_SUBSTRINGS = (
    # 360 全家桶
    "360tray",
    "360safe",
    "360sd",
    "360rp",
    "360rps",
    "360speed",
    "360box",
    "360base",
    "360desk",
    "360doctor",
    "360file",
    "360net",
    "360leak",
    "360hua",
    "360sdr",
    "zhudongfangyu",
    "softmgr",
    "qhsafe",
    "qhactive",
    "qhwatch",
    "qhsafemain",
    "qhsafetray",
    "deepscan",
    "liveupdate360",
    # 腾讯电脑管家
    "qqpc",
    "qqpcmgr",
    "qmpersonal",
    "pcmgr",
    "qqpcexternal",
    "qqpcrealtime",
    # 腾讯 IMA 知识库/AI 助手
    "tencentima",
    "imacopilot",
    "imaapp",
    "imahelper",
    "imaupdate",
    # 其它管家/优化
    "ludashi",
    "masterlu",
    "hipstray",
    "hipsdaemon",
    "wsctrl",
    "kxetray",
    "kxescore",
    "kingsoftantivirus",
)

# 常见无关程序（优先关闭）——精确进程名（不带 .exe，小写）
TARGET_PROCESS_NAMES = {
    # ---- 360 安全卫士 / 杀毒 / 软件管家 ----
    "360tray",
    "360safe",
    "360sd",
    "360rp",
    "360rps",
    "360speedup",
    "360speedld",
    "360box",
    "360box64",
    "360base",
    "360desktop",
    "360desktoplite",
    "360desktoplite32",
    "360desktoplite64",
    "360doctor",
    "360fileguard",
    "360netflow",
    "360leakfixer",
    "360hua",
    "360sdr",
    "360se",
    "360chrome",
    "360chromex",
    "zhudongfangyu",
    "softmgr",
    "softmgrlite",
    "softmanager",
    "qhactivedefense",
    "qhsafetray",
    "qhsafemain",
    "qhwatchdog",
    "deepscan",
    "liveupdate360",
    "safemon",
    "360wallpaper",
    "360browser",
    # ---- 腾讯电脑管家 ----
    "qqpctray",
    "qqpcrtp",
    "qqpcmgr",
    "qqpcsoftmgr",
    "qqpcupdate",
    "qqpcexternal",
    "qqpcrealtimespeedup",
    "qqpcdownload",
    "qqpcpatch",
    "qqpcnetflow",
    "qmpersonalcenter",
    "qqpcmgrupdate",
    "qqpctrayapp",
    "tencentdl",
    "tcquin",
    # ---- 腾讯 IMA ----
    "ima",
    "imaapp",
    "imacopilot",
    "imahelper",
    "imaupdate",
    "tencentima",
    "ima.desktop",
    "ima_desktop",
    # ---- 火绒 / 金山 / 鲁大师 等 ----
    "hipstray",
    "hipsdaemon",
    "wsctrl",
    "usysdiag",
    "kxetray",
    "kxescore",
    "kwsprotect64",
    "masterlu",
    "ludashi",
    "superlauncher",
    # 社交 / 办公协作（不含微信输入法）
    "wechat",
    "wechatappex",
    "weixin",
    "qq",
    "qqex",
    "tim",
    "dingtalk",
    "feishu",
    "lark",
    "telegram",
    "discord",
    "slack",
    "teams",
    "ms-teams",
    "skype",
    "yy",
    "douyin",
    "tiktok",
    "xunlei",
    "thunder",
    "baidunetdisk",
    "baidunetdiskhost",
    "quark",
    "kugou",
    "kuwo",
    "cloudmusic",
    "qqmusic",
    "spotify",
    "potplayer",
    "potplayer64",
    "vlc",
    "bilibili",
    "steam",
    "steamservice",
    "steamwebhelper",
    "epicgameslauncher",
    "origin",
    "eadesktop",
    "battle.net",
    "lolclient",
    "leagueclient",
    "leagueclientux",
    "wegame",
    "nvidia share",
    "nvcontainer",
    "nvidia web helper",
    "obs64",
    "obs32",
    "obs",
    "xsplit.core",
    "bandicam",
    "everything",
    "listary",
    "listaryhook",
    "snipaste",
    "pixpin",
    "sharex",
    "faststone",
    "fsviewer",
    "wps",
    "wpscloudsvr",
    "et",
    "wpp",
    "wpscenter",
    "excel",
    "winword",
    "powerpnt",
    "outlook",
    "onenote",
    "onedrive",
    "dropbox",
    "itunes",
    "applemobiledeviceservice",
    "node",
    "code",
    "code - insiders",
    "devenv",
    "idea64",
    "pycharm64",
    "webstorm64",
    "cursor",
    "windsurf",
    "notepad++",
    "sublime_text",
    "typora",
    "obsidian",
    "firefox",
    "msedge",
    "opera",
    "brave",
    "vivaldi",
    "sogouexplorer",
    "qqbrowser",
    "liebao",
    "maxthon",
    "youku",
    "iqiyi",
    "tencentvideo",
    "kgmusic",
    "baiduyun",
    "clash",
    "clash-verge",
    "clash verge",
    "v2rayn",
    "v2ray",
    "ssr",
    "shadowsocks",
    "netch",
    "proxifier",
    "fiddler",
    "charles",
    "wireshark",
    "postman",
    "navicat",
    "dbeaver",
    "redis-desktop-manager",
    "finalshell",
    "xshell",
    "xftp",
    "filezilla",
    "utorrent",
    "qbittorrent",
    "idman",
    "fdm",
    "motrix",
    "todesk",
    "sunloginclient",
    "orayboxsvc",
    "teamviewer",
    "anydesk",
    "rustdesk",
    "parsec",
    "zoom",
    "tencentmeeting",
    "wemeetapp",
    "wemeet",
    "larksuite",
    "mailmaster",
    "foxmail",
    "thunderbird",
    "adobe premiere pro",
    "afterfx",
    "photoshop",
    "illustrator",
    "acrobat",
    "acrobatnotificationclient",
    "ccxprocess",
    "creative cloud",
    "wallpaperengine",
    "rainmeter",
    "translucenttb",
    "powertoys",
    "powertoys.powerlauncher",
    "powertoys.fancyzones",
    "powertoys.keyboardmanagerengine",
    "syncthing",
    "megasync",
    "aliwangwang",
    "tmalldesk",
    "jdworkstation",
    "pddworkbench",
    "kuaishou",
    "wechatbrowser",
}


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    required: bool = True


@dataclass
class CleanupResult:
    closed: list[str] = field(default_factory=list)
    protected_skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> None:
    params = " ".join(f'"{a}"' for a in sys.argv)
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", sys.executable, params, None, 1
    )


def _creation_no_window() -> int:
    if sys.platform != "win32":
        return 0
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


def run_ps(script: str, timeout: int = 30) -> str:
    """Run PowerShell and return stdout text. Never hangs forever."""
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                script,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_creation_no_window(),
        )
        return (completed.stdout or "").strip()
    except subprocess.TimeoutExpired:
        return ""
    except Exception:
        return ""

def get_total_ram_gb() -> float:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
        # fallback
        out = run_ps(
            "(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"
        )
        return int(out) / (1024**3)
    return stat.ullTotalPhys / (1024**3)


def parse_mbps(speed_text: str) -> float:
    """Parse strings like '866.7 Mbps', '1 Gbps', '100 Mbps'."""
    if not speed_text:
        return 0.0
    text = speed_text.strip().lower().replace(",", "")
    m = re.search(r"([\d.]+)\s*(gbps|mbps|kbps|bps|g|m|k)?", text)
    if not m:
        return 0.0
    value = float(m.group(1))
    unit = (m.group(2) or "mbps").lower()
    if unit in ("gbps", "g"):
        return value * 1000.0
    if unit in ("mbps", "m"):
        return value
    if unit in ("kbps", "k"):
        return value / 1000.0
    if unit == "bps":
        return value / 1_000_000.0
    return value


def is_wifi6_or_better(description: str) -> bool:
    d = (description or "").lower()
    keywords = [
        "wi-fi 6",
        "wifi 6",
        "wi-fi6",
        "wifi6",
        "wi-fi 6e",
        "wifi 6e",
        "wi-fi 7",
        "wifi 7",
        "802.11ax",
        "802.11be",
        "ax201",
        "ax210",
        "ax211",
        "ax411",
        "be200",
        "be201",
        "fastconnect 6",
        "fastconnect 7",
        "fastconnect 6900",
        "fastconnect 7800",
        "fastconnect 6700",
        "fastconnect 6800",
        "mt7921",
        "mt7922",
        "mt7925",
        "rtl8852",
        "rtl8922",
    ]
    if any(k in d for k in keywords):
        return True
    # 常见命名：WiFi 6 / Wi‑Fi 6
    if re.search(r"wi[\-\s]?fi\s*[67]", d):
        return True
    return False


def get_active_adapters() -> list[dict]:
    script = r"""
$adapters = Get-NetAdapter | Where-Object { $_.Status -eq 'Up' }
foreach ($a in $adapters) {
    $desc = $a.InterfaceDescription
    $speed = $a.LinkSpeed
    $name = $a.Name
    $media = $a.MediaType
    Write-Output ("NAME={0}|DESC={1}|SPEED={2}|MEDIA={3}" -f $name, $desc, $speed, $media)
}
"""
    out = run_ps(script, timeout=12)
    adapters: list[dict] = []
    for line in out.splitlines():
        line = line.strip()
        if not line or "NAME=" not in line:
            continue
        parts = {}
        for token in line.split("|"):
            if "=" in token:
                k, v = token.split("=", 1)
                parts[k.strip().lower()] = v.strip()
        adapters.append(
            {
                "name": parts.get("name", ""),
                "desc": parts.get("desc", ""),
                "speed": parts.get("speed", ""),
                "media": parts.get("media", ""),
            }
        )
    return adapters


def find_chrome() -> str | None:
    candidates = [
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    # registry fallback
    try:
        out = run_ps(
            r"(Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe' -ErrorAction SilentlyContinue).'(default)'"
        )
        if out and os.path.isfile(out.strip('"')):
            return out.strip('"')
    except Exception:
        pass
    return None


def is_protected(process_name: str) -> bool:
    name = (process_name or "").lower().strip()
    if not name:
        return True
    # 先放行强制清理目标（避免被过宽保护规则挡住）
    if is_force_close_target(name):
        return False
    if name in PROTECTED_PROCESS_EXACT:
        return True
    for prefix in PROTECTED_PREFIXES:
        if name.startswith(prefix):
            return True
    # 微信输入法相关兜底
    if "wetype" in name or "wechatime" in name or "weixinime" in name:
        return True
    if name.endswith("ime") and name not in {"notepad", "sublime"}:
        if any(x in name for x in ("wetype", "sogou", "baidu", "qqpinyin", "microsoft", "chs")):
            return True
    return False


def is_force_close_target(process_name: str) -> bool:
    """360 / 腾讯管家 / IMA 等必须清理的目标。"""
    name = (process_name or "").lower().strip()
    if not name:
        return False
    # 绝不误杀微信输入法
    if "wetype" in name or name.startswith("wetype"):
        return False
    if name in TARGET_PROCESS_NAMES:
        return True
    for sub in FORCE_CLOSE_SUBSTRINGS:
        if sub in name:
            return True
    # 360 进程名通常以 360 开头
    if name.startswith("360"):
        return True
    # 腾讯管家
    if name.startswith("qqpc"):
        return True
    # IMA：进程名恰好为 ima，或以 ima 开头且不是 image*
    if name == "ima" or name.startswith("ima.") or name.startswith("ima_"):
        return True
    if name.startswith("ima") and not name.startswith("image") and not name.startswith("imap"):
        return True
    return False


def _list_processes_toolhelp() -> list[tuple[int, str]] | None:
    """Fast native process snapshot via CreateToolhelp32Snapshot. None if failed."""
    if sys.platform != "win32":
        return None
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ("dwSize", wintypes.DWORD),
                ("cntUsage", wintypes.DWORD),
                ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t),  # ULONG_PTR
                ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.windll.kernel32
        CreateToolhelp32Snapshot = kernel32.CreateToolhelp32Snapshot
        CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        Process32FirstW = kernel32.Process32FirstW
        Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        Process32FirstW.restype = wintypes.BOOL
        Process32NextW = kernel32.Process32NextW
        Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
        Process32NextW.restype = wintypes.BOOL
        CloseHandle = kernel32.CloseHandle

        snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if snap in (0, INVALID_HANDLE_VALUE, None):
            return None
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
            result: list[tuple[int, str]] = []
            if not Process32FirstW(snap, ctypes.byref(entry)):
                return None
            while True:
                name = (entry.szExeFile or "").strip()
                if name.lower().endswith(".exe"):
                    name = name[:-4]
                result.append((int(entry.th32ProcessID), name))
                if not Process32NextW(snap, ctypes.byref(entry)):
                    break
            return result
        finally:
            CloseHandle(snap)
    except Exception:
        return None


def _list_processes_tasklist() -> list[tuple[int, str]]:
    """Fallback: tasklist CSV (still much faster than PowerShell Get-Process)."""
    try:
        completed = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=_creation_no_window(),
        )
    except Exception:
        return []
    result: list[tuple[int, str]] = []
    for line in (completed.stdout or "").splitlines():
        line = line.strip()
        if not line:
            continue
        # "name.exe","pid","session","session#","mem"
        parts = re.findall(r'"([^"]*)"', line)
        if len(parts) < 2:
            continue
        name = parts[0]
        if name.lower().endswith(".exe"):
            name = name[:-4]
        try:
            pid = int(parts[1])
        except ValueError:
            continue
        result.append((pid, name))
    return result


def list_processes() -> list[tuple[int, str]]:
    """Return list of (pid, name). Prefer native snapshot; never block on PowerShell."""
    native = _list_processes_toolhelp()
    if native is not None:
        return native
    via_tasklist = _list_processes_tasklist()
    if via_tasklist:
        return via_tasklist
    # Last resort PowerShell (short timeout)
    script = r"""
Get-Process | ForEach-Object {
    Write-Output ("{0}|{1}" -f $_.Id, $_.ProcessName)
}
"""
    out = run_ps(script, timeout=12)
    result: list[tuple[int, str]] = []
    for line in out.splitlines():
        line = line.strip()
        if "|" not in line:
            continue
        pid_s, name = line.split("|", 1)
        try:
            result.append((int(pid_s), name.strip()))
        except ValueError:
            continue
    return result


def pid_still_running(pid: int) -> bool:
    """Cheap single-PID liveness check (no full process scan)."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
            )
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)
                return True
            # Access denied often means process exists but we can't open it
            err = ctypes.windll.kernel32.GetLastError()
            if err in (5,):  # ERROR_ACCESS_DENIED
                return True
            return False
        except Exception:
            pass
    return any(p == pid for p, _ in list_processes())

def should_close(process_name: str, aggressive: bool, windowed_pids: set[int] | None = None, pid: int = 0) -> bool:
    name = process_name.lower().strip()
    if is_protected(name):
        return False
    # 管家/安全软件/IMA：普通模式也强制清理
    if is_force_close_target(name):
        return True
    if name in TARGET_PROCESS_NAMES:
        return True
    if not aggressive:
        return False
    if name.startswith("svc") or name.endswith("svc"):
        # 管家类服务进程仍尝试关
        if is_force_close_target(name):
            return True
        return False
    if "exam" in name and "prep" in name:
        return False
    if windowed_pids and pid in windowed_pids:
        return True
    return False


def list_windowed_pids() -> set[int]:
    """PIDs that currently own a visible top-level window (native EnumWindows)."""
    pids: set[int] = set()
    if sys.platform != "win32":
        return pids
    try:
        user32 = ctypes.windll.user32
        EnumWindows = user32.EnumWindows
        IsWindowVisible = user32.IsWindowVisible
        GetWindowTextLengthW = user32.GetWindowTextLengthW
        GetWindowThreadProcessId = user32.GetWindowThreadProcessId

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _enum(hwnd, _lparam):
            try:
                if not IsWindowVisible(hwnd):
                    return True
                if GetWindowTextLengthW(hwnd) <= 0:
                    return True
                pid = wintypes.DWORD()
                GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value:
                    pids.add(int(pid.value))
            except Exception:
                pass
            return True

        EnumWindows(_enum, 0)
    except Exception:
        # fallback PowerShell (short)
        out = run_ps(
            r"Get-Process | Where-Object { $_.MainWindowHandle -ne 0 -and $_.MainWindowTitle } | ForEach-Object { $_.Id }",
            timeout=10,
        )
        for line in out.splitlines():
            line = line.strip()
            if line.isdigit():
                pids.add(int(line))
    return pids


def _no_window_flags() -> int:
    return _creation_no_window()


def _taskkill_pid(pid: int, timeout: float = 6.0) -> tuple[bool, str]:
    try:
        completed = subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_no_window_flags(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "taskkill 超时"
    except Exception as exc:
        return False, str(exc)
    if completed.returncode == 0:
        return True, ""
    return False, (completed.stderr or completed.stdout or "").strip()


def _taskkill_image(image_name: str, timeout: float = 8.0) -> tuple[bool, str]:
    """Kill by image name, e.g. 360Tray.exe"""
    if not image_name.lower().endswith(".exe"):
        image_name = image_name + ".exe"
    try:
        completed = subprocess.run(
            ["taskkill", "/IM", image_name, "/T", "/F"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=_no_window_flags(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "taskkill 超时"
    except Exception as exc:
        return False, str(exc)
    # 128 = not found, treat as ok-ish
    out = (completed.stderr or completed.stdout or "").strip()
    if completed.returncode == 0:
        return True, out
    if "not found" in out.lower() or "没有找到" in out or "not running" in out.lower():
        return True, out
    return False, out

def _stop_services(log: Callable[[str], None]) -> None:
    """Try stop known security/manager services (needs admin)."""
    if not is_admin():
        log("提示：非管理员，可能无法停止 360/腾讯管家 等受保护服务，建议「以管理员身份运行」。")
    for svc in TARGET_SERVICE_NAMES:
        try:
            # sc stop；忽略不存在
            completed = subprocess.run(
                ["sc", "stop", svc],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=_no_window_flags(),
                timeout=3,
            )
            msg = (completed.stdout or completed.stderr or "").strip().replace("\r", " ")
            if completed.returncode == 0:
                log(f"  已停止服务: {svc}")
            elif "1060" in msg or "指定的服务未安装" in msg or "does not exist" in msg.lower():
                continue
            elif "1062" in msg or "未启动" in msg or "not been started" in msg.lower():
                continue
            else:
                # 权限不足等
                if msg:
                    log(f"  服务 {svc}: {msg[:120]}")
        except Exception as exc:
            log(f"  服务 {svc} 停止异常: {exc}")


def close_background_apps(
    aggressive: bool = False,
    log: Callable[[str], None] | None = None,
    on_progress: Callable[..., None] | None = None,
) -> CleanupResult:
    """关闭无关后台。on_progress 可选，参数均为关键字：
    phase, current, total, item, closed, failed, done, indeterminate
    """
    log = log or (lambda _m: None)
    result = CleanupResult()

    def report(
        phase: str,
        *,
        current: int = 0,
        total: int = 0,
        item: str = "",
        done: bool = False,
        indeterminate: bool = False,
    ) -> None:
        if not on_progress:
            return
        try:
            on_progress(
                phase=phase,
                current=current,
                total=total,
                item=item,
                closed=list(result.closed),
                failed=list(result.failed),
                done=done,
                indeterminate=indeterminate,
            )
        except Exception:
            pass

    self_pid = os.getpid()
    report("正在扫描进程…", indeterminate=True)
    processes = list_processes()
    windowed_pids: set[int] = set()
    if aggressive:
        try:
            windowed_pids = list_windowed_pids()
            log(f"激进模式：检测到 {len(windowed_pids)} 个带窗口进程。")
        except Exception as exc:
            log(f"枚举窗口进程失败（回退为名单模式）: {exc}")

    wetype_running = [p for p in processes if "wetype" in p[1].lower()]
    if wetype_running:
        log(f"✓ 微信输入法进程 {len(wetype_running)} 个已保护，不会关闭。")
        for pid, name in wetype_running:
            result.protected_skipped.append(f"{name}({pid})")
    else:
        log("⚠ 未检测到 wetype（微信输入法）进程，稍后将尝试启动。")

    # 1) 先停管家/安全软件服务，降低“杀不死又拉起”
    log("—— 尝试停止 360 / 腾讯管家 等相关服务 ——")
    report("正在停止安全软件相关服务…", indeterminate=True)
    _stop_services(log)

    # 2) 多轮结束进程（安全软件常会自拉起，需重复）
    rounds = 3
    for round_i in range(1, rounds + 1):
        report(f"第 {round_i}/{rounds} 轮：扫描可关闭进程…", indeterminate=True)
        processes = list_processes()
        to_close: dict[str, list[int]] = {}
        for pid, name in processes:
            if pid == self_pid:
                continue
            if is_protected(name):
                continue
            if should_close(name, aggressive, windowed_pids, pid):
                to_close.setdefault(name, []).append(pid)

        if not to_close:
            if round_i == 1:
                log("没有匹配到可关闭的无关程序（或均已退出）。")
                report("没有匹配到可关闭的无关程序", current=0, total=0)
            else:
                log(f"第 {round_i} 轮：无需再关闭的进程。")
                report(f"第 {round_i} 轮：无需再关闭", current=0, total=0)
            break

        # 每类：1 次按映像名 + 各 PID 补刀
        work_items: list[tuple[str, str, int | None]] = []
        for name in sorted(to_close.keys(), key=str.lower):
            work_items.append(("image", name, None))
            for pid in to_close[name]:
                work_items.append(("pid", name, pid))

        total_n = len(work_items)
        log(
            f"第 {round_i}/{rounds} 轮：准备关闭 "
            f"{sum(len(v) for v in to_close.values())} 个进程（{len(to_close)} 类）…"
        )
        report(
            f"第 {round_i}/{rounds} 轮：准备关闭 {sum(len(v) for v in to_close.values())} 个进程",
            current=0,
            total=total_n,
        )

        for idx, (kind, name, pid) in enumerate(work_items, start=1):
            if kind == "image":
                report(
                    f"第 {round_i}/{rounds} 轮 · 按映像结束",
                    current=idx,
                    total=total_n,
                    item=f"{name}.exe",
                )
                ok_im, _msg_im = _taskkill_image(name)
                if ok_im:
                    log(f"  映像结束: {name}.exe")
            else:
                assert pid is not None
                report(
                    f"第 {round_i}/{rounds} 轮 · 关闭进程",
                    current=idx,
                    total=total_n,
                    item=f"{name} (PID {pid})",
                )
                ok, msg = _taskkill_pid(pid)
                tag = f"{name}({pid})"
                if ok or not pid_still_running(pid):
                    if tag not in result.closed:
                        result.closed.append(tag)
                    log(f"  已关闭: {name} (PID {pid})")
                else:
                    result.failed.append(f"{name}({pid}): {msg}")
                    log(f"  关闭失败: {name} (PID {pid}) {msg}")
                report(
                    f"第 {round_i}/{rounds} 轮 · 关闭进程",
                    current=idx,
                    total=total_n,
                    item=f"{name} (PID {pid})",
                )

        # 管家类再停一轮服务
        if round_i < rounds:
            report("等待并再次停止相关服务…", indeterminate=True)
            _stop_services(lambda _m: None)
            time.sleep(0.45)

    # 3) 收尾：再扫一遍是否还有 360/管家/IMA
    report("收尾扫描强制清理目标…", indeterminate=True)
    remain = []
    for pid, name in list_processes():
        if is_force_close_target(name) and not is_protected(name):
            remain.append(f"{name}({pid})")
            report("强制清理残留", item=f"{name} (PID {pid})", indeterminate=True)
            ok_pid, _ = _taskkill_pid(pid)
            _taskkill_image(name)
            tag = f"{name}({pid})"
            if ok_pid or not pid_still_running(pid):
                if tag not in result.closed:
                    result.closed.append(tag)
    if remain:
        left = [
            f"{n}({p})"
            for p, n in list_processes()
            if is_force_close_target(n) and not is_protected(n)
        ]
        if left:
            log("⚠ 以下管家/安全软件进程仍在（可能开启了自我保护，请管理员运行或手动退出）：")
            for item in left[:12]:
                log(f"    - {item}")
            result.failed.extend(left)
            report("部分安全软件仍残留", item="; ".join(left[:5]), indeterminate=True)
        else:
            log("✓ 360 / 腾讯管家 / IMA 等相关进程已清理干净。")
    else:
        log("✓ 未发现残留的 360 / 腾讯管家 / IMA 强制清理目标。")

    closed_n = len(result.closed)
    failed_n = len(result.failed)
    report(
        f"清理完成：成功 {closed_n}，失败 {failed_n}",
        current=1,
        total=1,
        done=True,
    )
    return result


def ensure_wetype(log: Callable[[str], None] | None = None) -> bool:
    """Ensure WeChat IME (wetype) is running."""
    log = log or (lambda _m: None)
    processes = list_processes()
    if any("wetype" in n.lower() for _, n in processes):
        log("✓ 微信输入法已在运行。")
        return True

    candidates = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "wetype", "WeType.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "WeType", "WeType.exe"),
        os.path.join(os.environ.get("ProgramFiles", ""), "WeType", "WeType.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", ""), "WeType", "WeType.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps\WeType.exe"),
    ]
    # 搜索常见安装路径
    search_roots = [
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
    ]
    for root in search_roots:
        if not root or not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            # 限制深度，避免太慢
            depth = dirpath[len(root):].count(os.sep)
            if depth > 3:
                dirnames.clear()
                continue
            for fn in filenames:
                if fn.lower() in {"wetype.exe", "wetype_service.exe", "wetype_server.exe"}:
                    candidates.append(os.path.join(dirpath, fn))
            if "wetype" not in dirpath.lower():
                # 只深入可能相关目录
                dirnames[:] = [d for d in dirnames if "wetype" in d.lower() or "weixin" in d.lower() or "wechat" in d.lower() or "tencent" in d.lower() or "input" in d.lower()]

    seen = set()
    for path in candidates:
        if not path or path in seen:
            continue
        seen.add(path)
        if os.path.isfile(path):
            try:
                subprocess.Popen(
                    [path],
                    cwd=os.path.dirname(path),
                    creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0,
                )
                log(f"✓ 已尝试启动微信输入法: {path}")
                return True
            except Exception as exc:
                log(f"启动失败 {path}: {exc}")
    log("⚠ 未找到微信输入法安装路径，请手动确认输入法可用。")
    return False


def probe_exam_page(
    url: str = EXAM_URL,
    samples: int = EXAM_PROBE_SAMPLES,
    timeout: float = EXAM_PROBE_TIMEOUT,
) -> CheckResult:
    """
    探测考试页交互延迟、传输速率与稳定性。
    连续多次请求，统计成功次数、平均/最小/最大延迟、抖动与粗略下载速率。
    """
    latencies: list[float] = []
    speeds_kbps: list[float] = []
    statuses: list[int] = []
    errors: list[str] = []

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36 ExamPrepTool/1.1"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
    }

    for i in range(samples):
        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                chunk = resp.read(256 * 1024)  # 最多读 256KB 估算速率
                code = int(getattr(resp, "status", 200) or 200)
            elapsed = time.perf_counter() - t0
            ms = elapsed * 1000.0
            latencies.append(ms)
            statuses.append(code)
            if elapsed > 0 and chunk is not None:
                kbps = (len(chunk) * 8.0 / 1000.0) / elapsed  # kbps
                speeds_kbps.append(kbps)
        except urllib.error.HTTPError as exc:
            elapsed = time.perf_counter() - t0
            # 4xx/5xx 仍有延迟参考，但记为失败
            ms = elapsed * 1000.0
            errors.append(f"HTTP {exc.code}")
            # 若服务器有响应，仍记录延迟供参考
            if ms > 0:
                latencies.append(ms)
                statuses.append(int(exc.code))
        except Exception as exc:
            errors.append(str(exc).split("\n")[0][:80])
        # 轻微间隔，避免被限流，也更接近真实交互节奏
        if i + 1 < samples:
            time.sleep(0.15)

    total = samples
    success_http = sum(1 for c in statuses if 200 <= c < 400)
    # 无状态码的算失败
    success = success_http if statuses else 0
    # 若有延迟记录但全是错误码，success 按 2xx/3xx
    success_rate = success / total if total else 0.0

    if not latencies and not statuses:
        err_tip = "；".join(errors[:2]) if errors else "未知错误"
        return CheckResult(
            name="考试页延迟/稳定性",
            ok=False,
            detail=(
                f"无法访问考试页面（{total} 次均失败）\n"
                f"地址：{url}\n"
                f"错误：{err_tip}"
            ),
            required=True,
        )

    avg = statistics.fmean(latencies)
    mn = min(latencies)
    mx = max(latencies)
    jitter = statistics.pstdev(latencies) if len(latencies) > 1 else 0.0
    avg_speed = statistics.fmean(speeds_kbps) if speeds_kbps else 0.0
    # 换算成更易读的 Mbps（粗略）
    avg_mbps = avg_speed / 1000.0

    # 判定：可达 + 成功率 + 延迟 + 抖动
    reachable_ok = success_rate >= EXAM_MIN_SUCCESS_RATE and success >= max(1, int(total * EXAM_MIN_SUCCESS_RATE))
    latency_good = avg <= EXAM_AVG_OK_MS
    latency_acceptable = avg <= EXAM_AVG_WARN_MS
    stable = jitter <= EXAM_JITTER_OK_MS or (mx - mn) <= EXAM_AVG_OK_MS

    if reachable_ok and latency_good and stable:
        ok = True
        required = True
        level = "稳定良好"
    elif reachable_ok and latency_acceptable:
        # 能开页但偏慢/抖动略大 → 建议优化（不阻断）
        ok = False
        required = False
        level = "可访问但偏慢或不稳"
    else:
        ok = False
        required = True
        level = "不满足考试交互要求"

    samples_txt = " / ".join(f"{x:.0f}ms" for x in latencies[:EXAM_PROBE_SAMPLES])
    detail = (
        f"{level}：成功率 {success}/{total}（{success_rate*100:.0f}%）\n"
        f"延迟：平均 {avg:.0f} ms · 最小 {mn:.0f} ms · 最大 {mx:.0f} ms · 抖动 {jitter:.0f} ms\n"
        f"粗略传输约 {avg_mbps:.2f} Mbps（页面采样）\n"
        f"各次：{samples_txt}\n"
        f"标准：成功率≥{int(EXAM_MIN_SUCCESS_RATE*100)}% · 平均≤{int(EXAM_AVG_OK_MS)}ms 良好 / ≤{int(EXAM_AVG_WARN_MS)}ms 可接受 · 抖动≤{int(EXAM_JITTER_OK_MS)}ms"
    )
    if errors:
        detail += "\n部分错误：" + "；".join(errors[:3])

    return CheckResult(
        name="考试页延迟/稳定性",
        ok=ok,
        detail=detail,
        required=required,
    )


def run_system_checks() -> list[CheckResult]:
    results: list[CheckResult] = []

    # RAM
    try:
        ram = get_total_ram_gb()
        results.append(
            CheckResult(
                name="运行内存",
                ok=ram >= MIN_RAM_GB,  # ≥ 15.8GB 即满足
                detail=f"当前约 {ram:.1f} GB（要求 ≥ {MIN_RAM_GB:g} GB）",
            )
        )
    except Exception as exc:
        results.append(CheckResult("运行内存", False, f"检测失败: {exc}"))

    # Network adapters
    try:
        adapters = get_active_adapters()
        if not adapters:
            results.append(
                CheckResult(
                    "网络连接",
                    False,
                    "未检测到已连接（Status=Up）的网卡，请先连接 Wi‑Fi/有线网络",
                )
            )
        else:
            wifi6_ok = False
            speed_ok = False
            details = []
            best_speed = 0.0
            best_desc = ""
            for a in adapters:
                desc = a["desc"]
                speed_mbps = parse_mbps(a["speed"])
                is_w6 = is_wifi6_or_better(desc)
                # 缩短过长设备名，避免 UI 挤成一团
                short_desc = desc if len(desc) <= 56 else desc[:53] + "..."
                tag = "Wi‑Fi 6+" if is_w6 else "普通网卡"
                details.append(f"· {a['name']}  ·  {short_desc}  ·  {a['speed'] or '未知'}  ·  {tag}")
                if is_w6:
                    wifi6_ok = True
                if speed_mbps >= MIN_LINK_MBPS:
                    speed_ok = True
                if speed_mbps > best_speed:
                    best_speed = speed_mbps
                    best_desc = short_desc

            # 有线千兆也视为速率合格；Wi‑Fi 6 检查针对无线考试场景
            # 若仅有有线且速率够，Wi‑Fi6 项单独说明
            has_wifi_like = any(
                "wlan" in a["name"].lower()
                or "wi-fi" in a["desc"].lower()
                or "wifi" in a["desc"].lower()
                or "802.11" in (a["media"] or "").lower()
                or "native 802.11" in (a["media"] or "").lower()
                for a in adapters
            )

            wifi_summary = (
                "已识别 Wi‑Fi 6 / 6E / 7 级别无线网卡"
                if wifi6_ok
                else (
                    "当前为有线连接，网卡等级可不作强制要求"
                    if not has_wifi_like
                    else "未识别到 Wi‑Fi 6 及以上无线网卡特征"
                )
            )
            results.append(
                CheckResult(
                    name="网卡等级（Wi‑Fi 6+）",
                    ok=wifi6_ok if has_wifi_like else True,
                    detail=wifi_summary + ("\n" + "\n".join(details) if details else ""),
                    required=has_wifi_like,
                )
            )
            results.append(
                CheckResult(
                    name="协议/链路速率",
                    ok=speed_ok,
                    detail=(
                        f"当前最高链路约 {best_speed:.1f} Mbps（要求 ≥ {MIN_LINK_MBPS} Mbps）"
                        + (f"\n最佳网卡：{best_desc}" if best_desc else "")
                        + ("\n" + "\n".join(details) if details else "")
                    ),
                )
            )
    except Exception as exc:
        results.append(CheckResult("网络检测", False, f"检测失败: {exc}"))

    # Chrome
    chrome = find_chrome()
    results.append(
        CheckResult(
            name="Google Chrome",
            ok=bool(chrome),
            detail=chrome or "未找到 Chrome，请先安装 Google Chrome 浏览器",
            required=True,
        )
    )

    # WeType
    try:
        procs = list_processes()
        wetype = [n for _, n in procs if "wetype" in n.lower()]
        results.append(
            CheckResult(
                name="微信输入法",
                ok=bool(wetype),
                detail=(
                    "运行中: " + ", ".join(sorted(set(wetype)))
                    if wetype
                    else "未检测到 wetype 进程（配置时会尝试自动启动）"
                ),
                required=False,
            )
        )
    except Exception as exc:
        results.append(CheckResult("微信输入法", False, f"检测失败: {exc}", required=False))

    # Admin
    results.append(
        CheckResult(
            name="管理员权限",
            ok=is_admin(),
            detail="已获得管理员权限" if is_admin() else "建议以管理员运行，以便更彻底清理后台进程",
            required=False,
        )
    )

    # 考试页延迟 / 速率 / 稳定性（访问真实答题 URL）
    try:
        results.append(probe_exam_page(EXAM_URL))
    except Exception as exc:
        results.append(
            CheckResult(
                name="考试页延迟/稳定性",
                ok=False,
                detail=f"探测异常：{exc}\n地址：{EXAM_URL}",
                required=True,
            )
        )

    return results


def open_exam_page(log: Callable[[str], None] | None = None) -> bool:
    log = log or (lambda _m: None)
    chrome = find_chrome()
    url = EXAM_URL
    if chrome:
        args = [
            chrome,
            "--new-window",
            "--start-fullscreen",
            "--disable-session-crashed-bubble",
            "--disable-features=InfiniteSessionRestore",
            url,
        ]
        try:
            subprocess.Popen(
                args,
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                if sys.platform == "win32"
                else 0,
            )
            log(f"✓ 已用 Chrome 全屏打开：{url}")
            return True
        except Exception as exc:
            log(f"Chrome 启动失败: {exc}，尝试系统默认方式…")
    try:
        webbrowser.open(url)
        log(f"✓ 已用默认浏览器打开：{url}")
        return True
    except Exception as exc:
        log(f"打开页面失败: {exc}")
        return False


class ExamPrepApp(tk.Tk):
    """Exam prep GUI — larger layout, card grid, unmet items clearly marked."""

    BG = "#eef2f7"
    SURFACE = "#ffffff"
    TEXT = "#0f172a"
    MUTED = "#64748b"
    LINE = "#dbe3ef"
    HEADER = "#1d4ed8"
    HEADER_DEEP = "#1e3a8a"
    OK = "#16a34a"
    OK_SOFT = "#ecfdf5"
    OK_BORDER = "#86efac"
    WARN = "#d97706"
    WARN_SOFT = "#fffbeb"
    WARN_BORDER = "#fcd34d"
    FAIL = "#dc2626"
    FAIL_SOFT = "#fef2f2"
    FAIL_BORDER = "#fca5a5"
    INFO_SOFT = "#eff6ff"
    INFO = "#1d4ed8"

    # 字体族：优先雅黑，保证卡片中文清晰可见
    _FF = "Microsoft YaHei UI"
    FONT = (_FF, 11)
    FONT_SM = (_FF, 10)
    FONT_XS = (_FF, 9)
    FONT_B = (_FF, 10, "bold")
    FONT_TITLE = (_FF, 18, "bold")
    FONT_H2 = (_FF, 13, "bold")
    FONT_NAME = (_FF, 12, "bold")
    FONT_BTN = (_FF, 11, "bold")
    FONT_CARD_TITLE = (_FF, 12, "bold")
    FONT_CARD_BODY = (_FF, 10)
    FONT_CARD_EXTRA = (_FF, 9)

    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_TITLE}  v{APP_VERSION}")
        self.configure(bg=self.BG)
        # 允许自由拖拽缩放（不要锁 maxsize）
        self.resizable(True, True)

        self.aggressive_var = tk.BooleanVar(value=False)
        self.auto_open_var = tk.BooleanVar(value=True)
        self._busy = False
        self._last_results: list[CheckResult] = []
        self._status_level = "idle"  # idle | ok | warn | fail

        # 默认普通窗口约 70% 屏；可自由放大缩小
        self._apply_default_window()
        self._build_ui()
        self.bind("<Configure>", self._on_window_configure)
        self.after(180, self.run_checks_async)

    def _apply_default_window(self) -> None:
        """Default ~70% of screen; freely resizable (no maxsize lock)."""
        self.update_idletasks()
        try:
            self.state("normal")
        except tk.TclError:
            pass

        sw = max(self.winfo_screenwidth(), 1024)
        sh = max(self.winfo_screenheight(), 700)

        # 默认约占屏 84%（在原 70% 基础上再大约 20%），可自由拖拽
        w = max(int(sw * 0.84), 1080)
        h = max(int(sh * 0.84), 760)
        # 不超过屏幕可用区
        w = min(w, sw - 32)
        h = min(h, sh - 48)

        # 最小尺寸合理即可；不要设置 maxsize，否则无法自由拖大
        self.minsize(900, 600)
        try:
            # 解除可能残留的 maxsize 限制
            self.maxsize(sw, sh)
        except tk.TclError:
            pass

        x = max((sw - w) // 2, 0)
        y = max((sh - h) // 2 - 8, 0)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self._win_scale = 1.0

    def _on_window_configure(self, event=None) -> None:
        """Adaptive spacing / wrap / log height when user resizes."""
        if event is not None and event.widget is not self:
            return
        # debounce
        if getattr(self, "_resize_after", None):
            try:
                self.after_cancel(self._resize_after)
            except Exception:
                pass
        self._resize_after = self.after(80, self._apply_adaptive_layout)

    def _apply_adaptive_layout(self) -> None:
        try:
            w = max(self.winfo_width(), 1)
            h = max(self.winfo_height(), 1)
        except tk.TclError:
            return

        # 相对 1100x770 的基准做缩放（70% 常见分辨率附近）
        scale = min(max(w / 1100.0, 0.85), 1.25) * 0.5 + min(max(h / 770.0, 0.85), 1.25) * 0.5
        self._win_scale = scale

        # 内边距：略紧凑、左右上下更对称
        pad = max(10, int(12 * scale))
        if hasattr(self, "body_frame"):
            self.body_frame.configure(padx=pad, pady=pad)

        # 按钮：保证中文完整显示
        btn_padx = max(12, int(13 * scale))
        btn_pady = max(7, int(9 * scale))
        primary_padx = max(16, int(18 * scale))
        primary_pady = max(9, int(10 * scale))
        btn_font = ("Microsoft YaHei UI", 10)
        primary_font = ("Microsoft YaHei UI", 11, "bold")

        for btn in getattr(self, "_adaptive_btns", []):
            try:
                if btn is getattr(self, "btn_run", None):
                    btn.configure(
                        font=primary_font,
                        padx=primary_padx,
                        pady=primary_pady,
                        width=0,
                    )
                else:
                    btn.configure(
                        font=btn_font,
                        padx=btn_padx,
                        pady=btn_pady,
                        width=0,
                    )
            except tk.TclError:
                pass

        # 操作区 / 汇总条：统一内边距
        panel_pad = max(10, int(12 * scale))
        if hasattr(self, "action_frame"):
            self.action_frame.configure(padx=panel_pad, pady=panel_pad)
        if hasattr(self, "summary_frame"):
            self.summary_frame.configure(padx=panel_pad, pady=max(8, int(10 * scale)))

        # 卡片网格：更紧凑、左右对称（同一 gap）
        if hasattr(self, "grid_wrap"):
            gap = 4  # 固定小间距，避免过大且不对称
            for slot in getattr(self, "card_slots", []):
                try:
                    slot.grid_configure(padx=gap, pady=gap)
                except tk.TclError:
                    pass

        # 卡片文字 wraplength
        self._refresh_all_card_wraps()
        if hasattr(self, "card_canvas"):
            try:
                self.card_canvas.configure(scrollregion=self.card_canvas.bbox("all"))
            except tk.TclError:
                pass

    def _refresh_all_card_wraps(self) -> None:
        if not hasattr(self, "grid_wrap"):
            return
        try:
            gw = max(self.grid_wrap.winfo_width(), 1)
            if gw < 40 and hasattr(self, "card_canvas"):
                gw = max(self.card_canvas.winfo_width(), 1)
        except tk.TclError:
            return
        # 两列，扣除小间距与左边条
        col_w = max(int(gw / 2) - 28, 200)
        for slot in getattr(self, "card_slots", []):
            for shell in slot.winfo_children():
                for body in shell.winfo_children():
                    for child in body.winfo_children():
                        labels = getattr(child, "_wrap_labels", None)
                        if not labels:
                            continue
                        for lbl in labels:
                            try:
                                lbl.configure(wraplength=col_w)
                            except tk.TclError:
                                pass

    def _build_ui(self) -> None:
        # 底部页脚先占位，避免内容把按钮挤出可视区
        footer = tk.Label(
            self,
            text=f"答题地址：{EXAM_URL}    ·    保护进程：微信输入法 wetype_*    ·    请在考试开始前完成配置",
            font=self.FONT_XS,
            bg="#e2e8f0",
            fg="#475569",
            pady=7,
        )
        footer.pack(fill=tk.X, side=tk.BOTTOM)

        # ---- Header ----
        header = tk.Frame(self, bg=self.HEADER, padx=20, pady=12)
        header.pack(fill=tk.X, side=tk.TOP)

        left = tk.Frame(header, bg=self.HEADER)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tk.Label(
            left,
            text="考试环境一键配置",
            font=self.FONT_TITLE,
            fg="white",
            bg=self.HEADER,
        ).pack(anchor="w")
        tk.Label(
            left,
            text="检测硬件  →  清理无关后台  →  保留微信输入法  →  启动 Chrome 答题页",
            font=self.FONT_SM,
            fg="#bfdbfe",
            bg=self.HEADER,
        ).pack(anchor="w", pady=(6, 0))

        right = tk.Frame(header, bg=self.HEADER)
        right.pack(side=tk.RIGHT, padx=(16, 0))
        self.header_status = tk.Label(
            right,
            text="  检测中…  ",
            font=self.FONT_B,
            fg=self.HEADER_DEEP,
            bg="#dbeafe",
            padx=14,
            pady=8,
        )
        self.header_status.pack(anchor="e")

        # ---- Body ----
        body = tk.Frame(self, bg=self.BG, padx=12, pady=10)
        body.pack(fill=tk.BOTH, expand=True)
        self.body_frame = body

        # 关键：先固定底部操作按钮，再让卡片区吃剩余空间
        bottom = tk.Frame(body, bg=self.BG)
        bottom.pack(side=tk.BOTTOM, fill=tk.X)

        # ---- Action panel：贴底 ----
        action = tk.Frame(
            bottom,
            bg=self.SURFACE,
            padx=12,
            pady=10,
            highlightbackground=self.LINE,
            highlightthickness=1,
        )
        action.pack(side=tk.BOTTOM, fill=tk.X, pady=(8, 0))
        self.action_frame = action

        opt = tk.Frame(action, bg=self.SURFACE)
        opt.pack(fill=tk.X, pady=(0, 8))
        tk.Checkbutton(
            opt,
            text="配置完成后自动打开答题页",
            variable=self.auto_open_var,
            font=self.FONT,
            bg=self.SURFACE,
            activebackground=self.SURFACE,
            fg=self.TEXT,
            anchor="w",
            padx=2,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.LEFT, padx=(0, 18))
        tk.Checkbutton(
            opt,
            text="激进清理（仍强制保护微信输入法与系统进程）",
            variable=self.aggressive_var,
            font=self.FONT,
            bg=self.SURFACE,
            activebackground=self.SURFACE,
            fg=self.TEXT,
            anchor="w",
            padx=2,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.LEFT)

        # ---- 清理进度面板（清理时显示）----
        self._build_cleanup_progress_ui(action)

        btn_row = tk.Frame(action, bg=self.SURFACE)
        btn_row.pack(fill=tk.X)

        self.btn_check = self._make_secondary_btn(btn_row, "重新检测", self.run_checks_async)
        self.btn_check.pack(side=tk.LEFT, padx=(0, 8))
        self.btn_admin = self._make_secondary_btn(btn_row, "以管理员身份重启", self._elevate)
        self.btn_admin.pack(side=tk.LEFT, padx=(0, 8))
        self.btn_open = self._make_secondary_btn(btn_row, "仅打开答题页", self.open_page_async)
        self.btn_open.pack(side=tk.RIGHT, padx=(8, 0))

        self.btn_run = tk.Button(
            btn_row,
            text="一键配置并进入考试",
            font=self.FONT_BTN,
            bg=self.HEADER,
            fg="white",
            activebackground=self.HEADER_DEEP,
            activeforeground="white",
            disabledforeground="#cbd5e1",
            relief=tk.FLAT,
            bd=0,
            padx=18,
            pady=10,
            width=0,
            cursor="hand2",
            command=self.run_all_async,
        )
        self.btn_run.pack(side=tk.RIGHT)
        self._bind_hover(self.btn_run, self.HEADER, self.HEADER_DEEP, fg="white", hfg="white")
        self._adaptive_btns = [self.btn_check, self.btn_admin, self.btn_open, self.btn_run]
        self._primary_label_ok = "一键配置并进入考试"
        self._primary_label_fail = "仍继续配置并进入"

        # ---- Top content: summary + cards ----
        top = tk.Frame(body, bg=self.BG)
        top.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        sec = tk.Frame(top, bg=self.BG)
        sec.pack(fill=tk.X, pady=(0, 6))
        tk.Label(
            sec,
            text="环境检测",
            font=self.FONT_H2,
            fg=self.TEXT,
            bg=self.BG,
        ).pack(side=tk.LEFT)
        tk.Label(
            sec,
            text="不满足项红色 · 建议项橙色 · 窗口可自由拖拽缩放",
            font=self.FONT_SM,
            fg=self.MUTED,
            bg=self.BG,
        ).pack(side=tk.LEFT, padx=(10, 0), pady=(1, 0))

        self.summary_frame = tk.Frame(top, bg=self.INFO_SOFT, padx=12, pady=8)
        self.summary_frame.pack(fill=tk.X, pady=(0, 6))

        self.summary_var = tk.StringVar(value="正在检测本机考试环境，请稍候…")
        self.summary_label = tk.Label(
            self.summary_frame,
            textvariable=self.summary_var,
            font=self.FONT,
            fg=self.INFO,
            bg=self.INFO_SOFT,
            anchor="w",
            justify=tk.LEFT,
        )
        self.summary_label.pack(fill=tk.X)

        chip_row = tk.Frame(self.summary_frame, bg=self.INFO_SOFT)
        chip_row.pack(fill=tk.X, pady=(6, 0))
        self.chip_ok = self._make_chip(chip_row, "已满足  0", self.OK_SOFT, self.OK, self.OK_BORDER)
        self.chip_warn = self._make_chip(chip_row, "建议优化  0", self.WARN_SOFT, self.WARN, self.WARN_BORDER)
        self.chip_fail = self._make_chip(chip_row, "不满足  0", self.FAIL_SOFT, self.FAIL, self.FAIL_BORDER)
        self.chip_ok.pack(side=tk.LEFT, padx=(0, 8))
        self.chip_warn.pack(side=tk.LEFT, padx=(0, 8))
        self.chip_fail.pack(side=tk.LEFT)

        # ---- 可滚动卡片区：避免矮窗口把文字挤没 ----
        scroll_host = tk.Frame(top, bg=self.BG)
        scroll_host.pack(fill=tk.BOTH, expand=True)

        self.card_canvas = tk.Canvas(
            scroll_host,
            bg=self.BG,
            highlightthickness=0,
            bd=0,
        )
        self.card_scroll = ttk.Scrollbar(
            scroll_host, orient=tk.VERTICAL, command=self.card_canvas.yview
        )
        self.card_canvas.configure(yscrollcommand=self.card_scroll.set)
        self.card_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.card_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.grid_wrap = tk.Frame(self.card_canvas, bg=self.BG)
        self._card_window = self.card_canvas.create_window(
            (0, 0), window=self.grid_wrap, anchor="nw"
        )

        def _on_grid_configure(_e=None) -> None:
            self.card_canvas.configure(scrollregion=self.card_canvas.bbox("all"))

        def _on_card_canvas_configure(event) -> None:
            self.card_canvas.itemconfigure(self._card_window, width=max(event.width, 1))
            self._refresh_all_card_wraps()

        self.grid_wrap.bind("<Configure>", _on_grid_configure)
        self.card_canvas.bind("<Configure>", _on_card_canvas_configure)

        def _wheel(event) -> str | None:
            if event.delta:
                self.card_canvas.yview_scroll(int(-event.delta / 120), "units")
            return None

        def _bind_wheel(_e=None) -> None:
            self.card_canvas.bind_all("<MouseWheel>", _wheel)

        def _unbind_wheel(_e=None) -> None:
            self.card_canvas.unbind_all("<MouseWheel>")

        self.card_canvas.bind("<Enter>", _bind_wheel)
        self.card_canvas.bind("<Leave>", _unbind_wheel)
        self.grid_wrap.bind("<Enter>", _bind_wheel)
        self.grid_wrap.bind("<Leave>", _unbind_wheel)

        self.card_slots: list[tk.Frame] = []
        self._rebuild_card_grid(2)
        for slot in self.card_slots:
            self._render_empty_card(slot, "等待检测…")

        # 初始自适应一次
        self.after(50, self._apply_adaptive_layout)

    def _make_chip(self, parent: tk.Widget, text: str, bg: str, fg: str, border: str) -> tk.Label:
        chip = tk.Label(
            parent,
            text=text,
            font=self.FONT_B,
            bg=bg,
            fg=fg,
            padx=10,
            pady=4,
            highlightbackground=border,
            highlightthickness=1,
        )
        return chip

    def _make_secondary_btn(self, parent: tk.Widget, text: str, command) -> tk.Button:
        btn = tk.Button(
            parent,
            text=text,
            font=self.FONT,
            bg="#f8fafc",
            fg=self.TEXT,
            activebackground="#e2e8f0",
            activeforeground=self.TEXT,
            disabledforeground="#94a3b8",
            relief=tk.FLAT,
            bd=0,
            padx=12,
            pady=8,
            width=0,
            cursor="hand2",
            highlightbackground=self.LINE,
            highlightthickness=1,
            command=command,
        )
        self._bind_hover(btn, "#f8fafc", "#e2e8f0")
        return btn

    def _bind_hover(
        self,
        widget: tk.Button,
        normal_bg: str,
        hover_bg: str,
        fg: str | None = None,
        hfg: str | None = None,
    ) -> None:
        nfg = fg if fg is not None else self.TEXT
        hover_fg = hfg if hfg is not None else nfg

        def on_enter(_e=None) -> None:
            if str(widget["state"]) == "disabled":
                return
            widget.configure(bg=hover_bg, fg=hover_fg)

        def on_leave(_e=None) -> None:
            if str(widget["state"]) == "disabled":
                return
            # keep dynamic primary colors if tagged
            if getattr(widget, "_dyn_bg", None):
                widget.configure(bg=widget._dyn_bg, fg=widget._dyn_fg)  # type: ignore[attr-defined]
            else:
                widget.configure(bg=normal_bg, fg=nfg)

        widget.bind("<Enter>", on_enter)
        widget.bind("<Leave>", on_leave)

    def _render_empty_card(self, slot: tk.Frame, text: str) -> None:
        for w in slot.winfo_children():
            w.destroy()
        shell = tk.Frame(slot, bg=self.LINE, padx=1, pady=1)
        shell.pack(fill=tk.X, expand=False)
        card = tk.Frame(shell, bg=self.SURFACE, padx=16, pady=20)
        card.pack(fill=tk.X, expand=False)
        tk.Label(
            card,
            text=text,
            font=self.FONT_CARD_BODY,
            fg=self.MUTED,
            bg=self.SURFACE,
        ).pack(anchor="w")

    def _style_for(self, r: CheckResult) -> dict:
        if r.ok:
            return {
                "level": "ok",
                "badge": "已满足",
                "mark": "✓",
                "accent": self.OK,
                "bg": self.OK_SOFT,
                "border": self.OK_BORDER,
                "badge_bg": "#dcfce7",
                "badge_fg": self.OK,
                "title_fg": self.TEXT,
            }
        if not r.required:
            return {
                "level": "warn",
                "badge": "建议优化",
                "mark": "!",
                "accent": self.WARN,
                "bg": self.WARN_SOFT,
                "border": self.WARN_BORDER,
                "badge_bg": "#fef3c7",
                "badge_fg": self.WARN,
                "title_fg": "#92400e",
            }
        return {
            "level": "fail",
            "badge": "不满足",
            "mark": "✗",
            "accent": self.FAIL,
            "bg": self.FAIL_SOFT,
            "border": self.FAIL_BORDER,
            "badge_bg": "#fee2e2",
            "badge_fg": self.FAIL,
            "title_fg": self.FAIL,
        }

    @staticmethod
    def _split_detail(detail: str) -> tuple[str, str]:
        lines = [ln.strip() for ln in (detail or "").splitlines() if ln.strip()]
        if not lines:
            return "无详情", ""
        summary = lines[0]
        extras = []
        for ln in lines[1:]:
            if len(ln) > 72:
                ln = ln[:69] + "..."
            extras.append(ln)
        return summary, "\n".join(extras)

    def fill_checks(self, results: list[CheckResult]) -> None:
        self._last_results = list(results)

        # unmet / warn first so problems show top-left
        def sort_key(r: CheckResult) -> tuple:
            if r.required and not r.ok:
                return (0, r.name)
            if (not r.required) and not r.ok:
                return (1, r.name)
            return (2, r.name)

        ordered = sorted(results, key=sort_key)

        ok_n = sum(1 for r in results if r.ok)
        warn_n = sum(1 for r in results if (not r.required) and not r.ok)
        fail_n = sum(1 for r in results if r.required and not r.ok)

        self.chip_ok.configure(text=f"已满足  {ok_n}")
        self.chip_warn.configure(text=f"建议优化  {warn_n}")
        self.chip_fail.configure(text=f"不满足  {fail_n}")

        if fail_n:
            self._status_level = "fail"
            msg = f"检测完成：{ok_n}/{len(results)} 项已满足，有 {fail_n} 项硬性条件「不满足」，请优先处理红色卡片。"
            self._set_summary(msg, self.FAIL_SOFT, self.FAIL)
            self.header_status.configure(text="  存在不满足项  ", bg="#fee2e2", fg=self.FAIL)
            self._set_primary_btn(self._primary_label_fail, bg="#c2410c", hover="#9a3412")
        elif warn_n:
            self._status_level = "warn"
            msg = f"检测完成：{ok_n}/{len(results)} 项已满足，有 {warn_n} 项建议优化（橙色，通常不阻断考试）。"
            self._set_summary(msg, self.WARN_SOFT, self.WARN)
            self.header_status.configure(text="  建议优化  ", bg="#fef3c7", fg=self.WARN)
            self._set_primary_btn(self._primary_label_ok, bg=self.HEADER, hover=self.HEADER_DEEP)
        else:
            self._status_level = "ok"
            msg = f"检测完成：全部 {len(results)} 项已满足，可以一键配置并进入考试。"
            self._set_summary(msg, self.OK_SOFT, self.OK)
            self.header_status.configure(text="  全部满足  ", bg="#dcfce7", fg=self.OK)
            self._set_primary_btn(self._primary_label_ok, bg="#15803d", hover="#166534")

        # 按检测项数量动态铺卡片（2 列），文字自然高度 + 可滚动
        self._rebuild_card_grid(len(ordered))
        for i, slot in enumerate(self.card_slots):
            for w in slot.winfo_children():
                w.destroy()
            if i < len(ordered):
                self._render_result_card(slot, ordered[i])
        self.after(30, self._apply_adaptive_layout)
        self.after(60, self._refresh_all_card_wraps)

    def _rebuild_card_grid(self, count: int) -> None:
        """Recreate 2-column slots; natural height so text is never crushed."""
        count = max(count, 1)
        for slot in getattr(self, "card_slots", []):
            try:
                slot.destroy()
            except tk.TclError:
                pass
        self.card_slots = []

        # 清掉旧 grid 配置
        for child in list(self.grid_wrap.winfo_children()):
            try:
                child.destroy()
            except tk.TclError:
                pass

        cols = 2
        rows = (count + cols - 1) // cols
        self.grid_wrap.columnconfigure(0, weight=1, uniform="c")
        self.grid_wrap.columnconfigure(1, weight=1, uniform="c")
        # 不用 uniform 行高把卡片压扁；每行按内容自然高度
        for r in range(max(rows, 8)):
            self.grid_wrap.rowconfigure(r, weight=0, minsize=0)

        # 左右对称：统一 gap，两列等宽
        gap = 4
        for i in range(count):
            r, c = divmod(i, cols)
            slot = tk.Frame(self.grid_wrap, bg=self.BG)
            slot.grid(row=r, column=c, sticky="nsew", padx=gap, pady=gap)
            slot.grid_propagate(True)
            self.card_slots.append(slot)

        if hasattr(self, "card_canvas"):
            self.grid_wrap.update_idletasks()
            self.card_canvas.configure(scrollregion=self.card_canvas.bbox("all"))

    def _set_summary(self, text: str, bg: str, fg: str) -> None:
        self.summary_var.set(text)
        self.summary_frame.configure(bg=bg)
        self.summary_label.configure(bg=bg, fg=fg)
        for chip_parent_bg in (self.chip_ok, self.chip_warn, self.chip_fail):
            # chips keep own colors; only strip bg changes
            pass
        # re-parent chips stay; update chip row bg by walking children
        for child in self.summary_frame.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=bg)

    def _set_primary_btn(self, text: str, bg: str, hover: str) -> None:
        self.btn_run.configure(text=text, bg=bg, activebackground=hover, fg="white")
        self.btn_run._dyn_bg = bg  # type: ignore[attr-defined]
        self.btn_run._dyn_fg = "white"  # type: ignore[attr-defined]
        self.btn_run._dyn_hover = hover  # type: ignore[attr-defined]

        def on_enter(_e=None) -> None:
            if str(self.btn_run["state"]) == "disabled":
                return
            self.btn_run.configure(bg=hover)

        def on_leave(_e=None) -> None:
            if str(self.btn_run["state"]) == "disabled":
                return
            self.btn_run.configure(bg=bg)

        self.btn_run.bind("<Enter>", on_enter)
        self.btn_run.bind("<Leave>", on_leave)

    def _render_result_card(self, slot: tk.Frame, r: CheckResult) -> None:
        st = self._style_for(r)
        summary, extra = self._split_detail(r.detail)

        # border shell — 紧凑对称卡片
        shell = tk.Frame(slot, bg=st["border"], padx=1, pady=1)
        shell.pack(fill=tk.BOTH, expand=True)

        body = tk.Frame(shell, bg=st["bg"])
        body.pack(fill=tk.BOTH, expand=True)

        accent = tk.Frame(body, bg=st["accent"], width=5)
        accent.pack(side=tk.LEFT, fill=tk.Y)
        accent.pack_propagate(False)

        content = tk.Frame(body, bg=st["bg"], padx=10, pady=8)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        top = tk.Frame(content, bg=st["bg"])
        top.pack(fill=tk.X)

        badge = tk.Label(
            top,
            text=f" {st['mark']}  {st['badge']} ",
            font=self.FONT_B,
            bg=st["badge_bg"],
            fg=st["badge_fg"],
            padx=6,
            pady=2,
        )
        badge.pack(side=tk.LEFT)

        if st["level"] == "fail":
            flag = tk.Label(
                top,
                text=" 需要处理 ",
                font=self.FONT_SM,
                bg=self.FAIL,
                fg="white",
                padx=5,
                pady=2,
            )
            flag.pack(side=tk.RIGHT)

        title = tk.Label(
            content,
            text=r.name,
            font=self.FONT_CARD_TITLE,
            fg=st["title_fg"],
            bg=st["bg"],
            anchor="w",
        )
        title.pack(fill=tk.X, pady=(6, 2))

        sum_lbl = tk.Label(
            content,
            text=summary,
            font=self.FONT_CARD_BODY,
            fg="#1e293b" if r.ok else st["title_fg"],
            bg=st["bg"],
            anchor="w",
            justify=tk.LEFT,
            wraplength=420,
        )
        sum_lbl.pack(fill=tk.X)

        wrap_labels = [sum_lbl]
        if extra:
            extra_lbl = tk.Label(
                content,
                text=extra,
                font=self.FONT_CARD_EXTRA,
                fg="#475569",
                bg=st["bg"],
                anchor="nw",
                justify=tk.LEFT,
                wraplength=420,
            )
            extra_lbl.pack(fill=tk.X, pady=(4, 0))
            wrap_labels.append(extra_lbl)

        content._wrap_labels = wrap_labels  # type: ignore[attr-defined]

        # 仅描边反馈，不改文字色，避免“字没了”
        def _enter(_e=None, s=shell, c=st["accent"]) -> None:
            s.configure(bg=c)

        def _leave(_e=None, s=shell, c=st["border"]) -> None:
            s.configure(bg=c)

        for w in (shell, body, content, top, title, sum_lbl, badge):
            w.bind("<Enter>", _enter, add="+")
            w.bind("<Leave>", _leave, add="+")

        def _resize(_event=None) -> None:
            ww = max(content.winfo_width() - 10, 200)
            for lbl in wrap_labels:
                try:
                    lbl.configure(wraplength=ww)
                except tk.TclError:
                    pass

        content.bind("<Configure>", _resize)

    def _build_cleanup_progress_ui(self, parent: tk.Frame) -> None:
        """清理无关进程时的进度条 + 已关闭列表。"""
        self.progress_frame = tk.Frame(
            parent,
            bg="#f8fafc",
            highlightbackground=self.LINE,
            highlightthickness=1,
            padx=12,
            pady=10,
        )
        # 默认隐藏，清理时再 pack

        head = tk.Frame(self.progress_frame, bg="#f8fafc")
        head.pack(fill=tk.X)

        tk.Label(
            head,
            text="清理无关后台",
            font=self.FONT_B,
            fg=self.TEXT,
            bg="#f8fafc",
        ).pack(side=tk.LEFT)

        self.progress_pct_var = tk.StringVar(value="")
        self.progress_pct_label = tk.Label(
            head,
            textvariable=self.progress_pct_var,
            font=self.FONT_B,
            fg=self.HEADER,
            bg="#f8fafc",
        )
        self.progress_pct_label.pack(side=tk.RIGHT)

        self.progress_phase_var = tk.StringVar(value="准备清理…")
        tk.Label(
            self.progress_frame,
            textvariable=self.progress_phase_var,
            font=self.FONT_SM,
            fg=self.MUTED,
            bg="#f8fafc",
            anchor="w",
        ).pack(fill=tk.X, pady=(6, 2))

        self.progress_item_var = tk.StringVar(value="")
        tk.Label(
            self.progress_frame,
            textvariable=self.progress_item_var,
            font=self.FONT,
            fg=self.TEXT,
            bg="#f8fafc",
            anchor="w",
        ).pack(fill=tk.X, pady=(0, 6))

        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Cleanup.Horizontal.TProgressbar",
            troughcolor="#e2e8f0",
            background=self.HEADER,
            bordercolor="#e2e8f0",
            lightcolor=self.HEADER,
            darkcolor=self.HEADER,
            thickness=14,
        )
        self.progress_bar = ttk.Progressbar(
            self.progress_frame,
            orient=tk.HORIZONTAL,
            mode="determinate",
            maximum=100,
            value=0,
            style="Cleanup.Horizontal.TProgressbar",
        )
        self.progress_bar.pack(fill=tk.X)

        list_head = tk.Frame(self.progress_frame, bg="#f8fafc")
        list_head.pack(fill=tk.X, pady=(8, 2))
        tk.Label(
            list_head,
            text="已关闭的进程",
            font=self.FONT_SM,
            fg=self.MUTED,
            bg="#f8fafc",
        ).pack(side=tk.LEFT)
        self.progress_count_var = tk.StringVar(value="成功 0 · 失败 0")
        tk.Label(
            list_head,
            textvariable=self.progress_count_var,
            font=self.FONT_SM,
            fg=self.MUTED,
            bg="#f8fafc",
        ).pack(side=tk.RIGHT)

        list_wrap = tk.Frame(self.progress_frame, bg="#f8fafc")
        list_wrap.pack(fill=tk.BOTH, expand=True)

        self.killed_list = tk.Listbox(
            list_wrap,
            height=5,
            font=("Consolas", 9),
            bg="#ffffff",
            fg=self.TEXT,
            selectbackground="#dbeafe",
            selectforeground=self.TEXT,
            activestyle="none",
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground=self.LINE,
            highlightcolor=self.HEADER,
            borderwidth=0,
        )
        killed_scroll = ttk.Scrollbar(
            list_wrap, orient=tk.VERTICAL, command=self.killed_list.yview
        )
        self.killed_list.configure(yscrollcommand=killed_scroll.set)
        self.killed_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        killed_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self._progress_visible = False
        self._progress_closed_shown: set[str] = set()
        self._progress_failed_shown: set[str] = set()

    def _show_cleanup_progress(self) -> None:
        if self._progress_visible:
            return
        # 插在选项与按钮之间
        self.progress_frame.pack(fill=tk.X, pady=(0, 10), before=self.btn_run.master)
        self._progress_visible = True

    def _hide_cleanup_progress(self) -> None:
        if not self._progress_visible:
            return
        self.progress_frame.pack_forget()
        self._progress_visible = False

    def _reset_cleanup_progress(self) -> None:
        self._progress_closed_shown.clear()
        self._progress_failed_shown.clear()
        self.progress_phase_var.set("准备清理…")
        self.progress_item_var.set("")
        self.progress_pct_var.set("")
        self.progress_count_var.set("成功 0 · 失败 0")
        try:
            self.progress_bar.stop()
        except tk.TclError:
            pass
        self.progress_bar.configure(mode="determinate", maximum=100, value=0)
        self.killed_list.delete(0, tk.END)

    def _on_cleanup_progress(
        self,
        *,
        phase: str = "",
        current: int = 0,
        total: int = 0,
        item: str = "",
        closed: list[str] | None = None,
        failed: list[str] | None = None,
        done: bool = False,
        indeterminate: bool = False,
    ) -> None:
        """线程安全：调度到主线程刷新进度 UI（节流，避免刷爆消息队列）。"""
        closed = list(closed or [])
        failed = list(failed or [])
        now = time.monotonic()
        last = getattr(self, "_progress_last_ui", 0.0)
        # 强制刷新：完成态 / 列表变化 / 间隔 ≥ 80ms
        must = done or len(closed) != len(getattr(self, "_progress_closed_shown", set())) or (
            len(failed) != len(getattr(self, "_progress_failed_shown", set()))
        )
        if not must and (now - last) < 0.08:
            return
        self._progress_last_ui = now
        self.after(
            0,
            lambda: self._apply_cleanup_progress(
                phase=phase,
                current=current,
                total=total,
                item=item,
                closed=closed,
                failed=failed,
                done=done,
                indeterminate=indeterminate,
            ),
        )

    def _apply_cleanup_progress(
        self,
        *,
        phase: str = "",
        current: int = 0,
        total: int = 0,
        item: str = "",
        closed: list[str] | None = None,
        failed: list[str] | None = None,
        done: bool = False,
        indeterminate: bool = False,
    ) -> None:
        closed = closed or []
        failed = failed or []
        self._show_cleanup_progress()

        if phase:
            self.progress_phase_var.set(phase)
        if item:
            self.progress_item_var.set(f"当前：{item}")
        elif done:
            self.progress_item_var.set("全部处理完毕")
        elif indeterminate:
            self.progress_item_var.set("处理中…")

        try:
            self.progress_bar.stop()
        except tk.TclError:
            pass

        if indeterminate and not done:
            self.progress_bar.configure(mode="indeterminate")
            self.progress_bar.start(12)
            self.progress_pct_var.set("…")
            self.header_status.configure(
                text="  清理中…  ", bg="#dbeafe", fg=self.HEADER
            )
        else:
            self.progress_bar.configure(mode="determinate")
            if total > 0:
                pct = max(0, min(100, int(round(100.0 * current / total))))
                self.progress_bar.configure(maximum=100, value=pct)
                self.progress_pct_var.set(f"{current}/{total}  ({pct}%)")
                self.header_status.configure(
                    text=f"  清理 {current}/{total}  ",
                    bg="#dbeafe",
                    fg=self.HEADER,
                )
            elif done:
                self.progress_bar.configure(maximum=100, value=100)
                self.progress_pct_var.set("完成")
            else:
                self.progress_bar.configure(maximum=100, value=0)
                self.progress_pct_var.set("")

        # 增量追加已关闭 / 失败项
        for name in closed:
            if name in self._progress_closed_shown:
                continue
            self._progress_closed_shown.add(name)
            self.killed_list.insert(tk.END, f"✓ {name}")
            self.killed_list.itemconfig(tk.END, fg="#15803d")
            self.killed_list.see(tk.END)

        for name in failed:
            key = f"fail:{name}"
            if key in self._progress_failed_shown:
                continue
            self._progress_failed_shown.add(key)
            short = name if len(name) <= 80 else name[:77] + "…"
            self.killed_list.insert(tk.END, f"✗ {short}")
            self.killed_list.itemconfig(tk.END, fg="#dc2626")
            self.killed_list.see(tk.END)

        self.progress_count_var.set(
            f"成功 {len(self._progress_closed_shown)} · 失败 {len(self._progress_failed_shown)}"
        )

        if done:
            try:
                self.progress_bar.stop()
            except tk.TclError:
                pass
            self.progress_bar.configure(mode="determinate", maximum=100, value=100)
            self.progress_pct_var.set("完成")
            n_ok = len(self._progress_closed_shown)
            n_fail = len(self._progress_failed_shown)
            if n_fail:
                self.header_status.configure(
                    text=f"  清理完成 {n_ok}，失败 {n_fail}  ",
                    bg="#fef3c7",
                    fg=self.WARN,
                )
            else:
                self.header_status.configure(
                    text=f"  已清理 {n_ok} 个  ",
                    bg="#dcfce7",
                    fg=self.OK,
                )

    def log(self, msg: str) -> None:
        """日志区已移除；保留空实现，避免后台流程调用报错。"""
        return

    def _ui(self, fn: Callable[[], None]) -> None:
        """在主线程执行 UI 操作（Tk 非线程安全，跨线程直接改控件会卡死）。"""
        try:
            if threading.current_thread() is threading.main_thread():
                fn()
            else:
                self.after(0, fn)
        except Exception:
            pass

    def set_busy(self, busy: bool) -> None:
        # 标志立即写入，防止连点；控件状态必须主线程更新
        self._busy = busy

        def apply() -> None:
            state = tk.DISABLED if busy else tk.NORMAL
            for btn in (self.btn_check, self.btn_run, self.btn_open, self.btn_admin):
                try:
                    btn.configure(state=state)
                except tk.TclError:
                    pass
            if busy:
                try:
                    self.header_status.configure(
                        text="  处理中…  ", bg="#dbeafe", fg=self.HEADER
                    )
                except tk.TclError:
                    pass
            else:
                if self._last_results and not self._progress_visible:
                    self.fill_checks(self._last_results)

        self._ui(apply)

    def set_status(self, text: str, *, bg: str | None = None, fg: str | None = None) -> None:
        bg = bg or "#dbeafe"
        fg = fg or self.HEADER

        def apply() -> None:
            try:
                self.header_status.configure(text=f"  {text}  ", bg=bg, fg=fg)
            except tk.TclError:
                pass

        self._ui(apply)

    def _set_flow_step(self, step: int, total: int, title: str, detail: str = "") -> None:
        """一键配置全流程步骤进度（检测阶段也有可见反馈）。"""

        def apply() -> None:
            self._show_cleanup_progress()
            self.progress_phase_var.set(f"步骤 {step}/{total} · {title}")
            self.progress_item_var.set(detail or title)
            try:
                self.progress_bar.stop()
            except tk.TclError:
                pass
            self.progress_bar.configure(mode="determinate", maximum=total, value=max(0, step - 1))
            pct = int(round(100.0 * max(0, step - 1) / total)) if total else 0
            self.progress_pct_var.set(f"{step}/{total}  ({pct}%)")
            self.header_status.configure(
                text=f"  {title} ({step}/{total})  ",
                bg="#dbeafe",
                fg=self.HEADER,
            )

        self._ui(apply)

    def _elevate(self) -> None:
        if is_admin():
            messagebox.showinfo(APP_TITLE, "当前已是管理员权限。")
            return
        try:
            relaunch_as_admin()
            self.destroy()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"提权失败：{exc}")

    def _dialog_on_main(self, kind: str, message: str, timeout: float = 600.0) -> bool:
        """在主线程弹窗；工作线程等待结果。超时返回 False，避免永久挂死。"""
        if threading.current_thread() is threading.main_thread():
            if kind == "yesno":
                return bool(messagebox.askyesno(APP_TITLE, message))
            if kind == "error":
                messagebox.showerror(APP_TITLE, message)
                return True
            messagebox.showinfo(APP_TITLE, message)
            return True

        holder: dict[str, bool] = {}
        event = threading.Event()

        def _show() -> None:
            try:
                if kind == "yesno":
                    holder["v"] = bool(messagebox.askyesno(APP_TITLE, message))
                elif kind == "error":
                    messagebox.showerror(APP_TITLE, message)
                    holder["v"] = True
                else:
                    messagebox.showinfo(APP_TITLE, message)
                    holder["v"] = True
            except Exception:
                holder["v"] = False
            finally:
                event.set()

        try:
            self.after(0, _show)
        except Exception:
            return False
        if not event.wait(timeout=timeout):
            return False
        return bool(holder.get("v", False))

    def _ask_yes_no(self, message: str) -> bool:
        return self._dialog_on_main("yesno", message)

    def _show_info(self, message: str) -> None:
        self._dialog_on_main("info", message)

    def _show_error(self, message: str) -> None:
        self._dialog_on_main("error", message)

    def run_checks_async(self) -> None:
        if self._busy:
            return

        def work() -> None:
            self.set_busy(True)
            self.set_status("环境检测中…")
            self.log("—— 开始环境检测 ——")
            try:
                results = run_system_checks()
                self._last_results = results
                self._ui(lambda: self.fill_checks(results))
                for r in results:
                    if r.ok:
                        self.log(f"✓ {r.name}: {r.detail.splitlines()[0]}")
                    elif r.required:
                        self.log(f"✗ 不满足 · {r.name}: {r.detail.splitlines()[0]}")
                    else:
                        self.log(f"⚠ 建议 · {r.name}: {r.detail.splitlines()[0]}")
                required_fail = [r for r in results if r.required and not r.ok]
                if required_fail:
                    self.log(f"存在 {len(required_fail)} 项硬性要求不满足：{ '、'.join(x.name for x in required_fail)}")
                else:
                    self.log("硬性检测项均已满足。")
            except Exception as exc:
                self.log(f"检测异常: {exc}")
            finally:
                self.set_busy(False)
                self.log("—— 检测结束 ——\n")

        threading.Thread(target=work, daemon=True).start()

    def open_page_async(self) -> None:
        if self._busy:
            return

        def work() -> None:
            self.set_busy(True)
            self.set_status("打开答题页…")
            try:
                open_exam_page(self.log)
            finally:
                self.set_busy(False)

        threading.Thread(target=work, daemon=True).start()

    def run_all_async(self) -> None:
        if self._busy:
            return

        def work() -> None:
            total_steps = 5
            self.set_busy(True)
            self._ui(self._reset_cleanup_progress)
            self._ui(self._show_cleanup_progress)
            try:
                self.log("========== 一键配置开始 ==========")
                if not is_admin():
                    self.log("提示：当前非管理员，部分进程可能无法关闭。")

                self._set_flow_step(1, total_steps, "环境检测", "正在检测内存 / 网卡 / Chrome / 考试页…")
                results = run_system_checks()
                # store before set_busy(False) path; update UI on main thread carefully
                self._last_results = results
                self._ui(lambda r=results: self.fill_checks(r))
                hard_fail = [r for r in results if r.required and not r.ok]
                for r in results:
                    if r.ok:
                        self.log(f"✓ {r.name}: {r.detail.splitlines()[0]}")
                    elif r.required:
                        self.log(f"✗ 不满足 · {r.name}: {r.detail.splitlines()[0]}")
                    else:
                        self.log(f"⚠ 建议 · {r.name}: {r.detail.splitlines()[0]}")

                if hard_fail:
                    names = "、".join(r.name for r in hard_fail)
                    self.log(f"⚠ 硬性条件不满足：{names}")
                    self.set_status("等待确认…", bg="#fef3c7", fg=self.WARN)
                    cont = self._ask_yes_no(
                        f"以下项目【不满足】考试要求：\n\n{names}\n\n"
                        "仍要继续清理后台并尝试打开考试页吗？\n"
                        "（未达标可能影响考试体验或被监考系统拦截）"
                    )
                    if not cont:
                        self.log("用户取消后续步骤。")
                        self.set_status("已取消", bg="#e2e8f0", fg=self.MUTED)
                        return

                self._set_flow_step(2, total_steps, "启动微信输入法", "确保 wetype 可用…")
                self.log("\n—— 确保微信输入法 ——")
                ensure_wetype(self.log)

                self._set_flow_step(3, total_steps, "清理无关后台", "开始扫描并关闭进程…")
                self.log("\n—— 清理无关后台 ——")
                cleanup = close_background_apps(
                    aggressive=self.aggressive_var.get(),
                    log=self.log,
                    on_progress=self._on_cleanup_progress,
                )
                self.log(
                    f"清理完成：成功 {len(cleanup.closed)}，失败 {len(cleanup.failed)}。"
                )

                self._set_flow_step(4, total_steps, "复核微信输入法", "再次确认输入法仍在运行…")
                self.log("\n—— 复核微信输入法 ——")
                ensure_wetype(self.log)
                procs = list_processes()
                wetype = [f"{n}({pid})" for pid, n in procs if "wetype" in n.lower()]
                if wetype:
                    self.log("✓ 微信输入法保护确认：" + ", ".join(wetype))
                else:
                    self.log("⚠ 微信输入法仍未运行，请手动打开微信输入法。")

                self._set_flow_step(5, total_steps, "打开考试页", "启动 Chrome…")
                if self.auto_open_var.get():
                    self.log("\n—— 启动考试页面 ——")
                    open_exam_page(self.log)
                    self.log("提示：考试系统通常要求全屏且禁止切屏，请勿切换窗口。")
                else:
                    self.log("已跳过自动打开答题页（可点「仅打开答题页」）。")

                self.log("========== 一键配置完成 ==========\n")
                closed_n = len(cleanup.closed)
                failed_n = len(cleanup.failed)
                summary = f"已关闭 {closed_n} 个进程" + (
                    f"，失败 {failed_n}" if failed_n else ""
                )
                self.set_status("配置完成", bg="#dcfce7", fg=self.OK)

                def _finish_ui(s=summary) -> None:
                    try:
                        self.progress_bar.stop()
                    except tk.TclError:
                        pass
                    self.progress_phase_var.set("配置完成")
                    self.progress_item_var.set(s)
                    self.progress_bar.configure(mode="determinate", maximum=100, value=100)
                    self.progress_pct_var.set("完成")

                self._ui(_finish_ui)
                self._show_info(
                    "配置流程已完成。\n\n"
                    "请确认：\n"
                    "1. 微信输入法可正常打字\n"
                    "2. Chrome 已进入答题页\n"
                    "3. 按监考要求保持全屏，不要切屏"
                )
            except Exception as exc:
                self.log(f"配置失败: {exc}")
                self.set_status("配置失败", bg="#fee2e2", fg=self.FAIL)
                self._show_error(f"配置过程出错：\n{exc}")
            finally:
                self.set_busy(False)

        threading.Thread(target=work, daemon=True).start()


def resource_path(relative: str) -> str:
    """Resolve path for both source run and PyInstaller onefile."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return os.path.join(base, relative)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative)


def main() -> None:
    # 高 DPI 感知，避免模糊
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    app = ExamPrepApp()
    icon = resource_path("app.ico")
    if os.path.isfile(icon):
        try:
            app.iconbitmap(icon)
        except Exception:
            pass
    app.mainloop()


if __name__ == "__main__":
    main()
