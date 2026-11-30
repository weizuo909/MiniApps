# -*- coding: utf-8 -*-
"""灵感工坊小程序运行环境预装：VC++、长路径、WebView2、批量归正模型运行时。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import winreg
from dataclasses import dataclass, field
from pathlib import Path
from tkinter import BOTH, DISABLED, END, LEFT, NORMAL, RIGHT, WORD, BooleanVar, Canvas, Frame, Label, StringVar, Tk, messagebox, scrolledtext

APP_TITLE = "批量归正环境配置"
APP_VERSION = "1.0.0"
VENDOR = "ZhonghanTiandao"
PRODUCT = "PracticeWorkbench"
RUNTIME_NAME = "paddleocr-py312"
MODEL_NAME = "PP-LCNet_x1_0_doc_ori"
ENV_PYTHON = "ZT_WORKBENCH_PADDLEOCR_PYTHON"
ENV_MODEL = "ZT_WORKBENCH_DOC_ORIENTATION_MODEL_DIR"
ENV_PADDLE_CHECK = "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"
WEBVIEW2_BOOTSTRAP = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
VC_MIN_MAJOR, VC_MIN_MINOR = 14, 40

try:
    import ctypes
    from ctypes import wintypes
except Exception:  # pragma: no cover
    ctypes = None  # type: ignore[assignment]


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_path(*parts: str) -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(str(getattr(sys, "_MEIPASS"))).joinpath(*parts)
    return Path(__file__).resolve().parent.joinpath(*parts)


def is_admin() -> bool:
    if ctypes is None:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> None:
    if ctypes is None:
        raise RuntimeError("当前环境无法申请管理员权限。")
    if getattr(sys, "frozen", False):
        executable = sys.executable
        params = " ".join(f'"{item}"' for item in sys.argv[1:])
    else:
        executable = sys.executable
        params = " ".join(f'"{item}"' for item in [str(Path(__file__).resolve()), *sys.argv[1:]])
    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
    if rc <= 32:
        raise RuntimeError(f"管理员提权失败，返回码 {rc}。")


def program_data_root() -> Path:
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / VENDOR / PRODUCT


def local_data_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / VENDOR / PRODUCT


def preferred_runtime_root() -> Path:
    return program_data_root() / "Runtime" / RUNTIME_NAME


def preferred_model_root() -> Path:
    return program_data_root() / "Runtime" / "models" / MODEL_NAME


def fallback_runtime_root() -> Path:
    return local_data_root() / "Runtime" / RUNTIME_NAME


def fallback_model_root() -> Path:
    return local_data_root() / "Runtime" / "models" / MODEL_NAME


def win_long(path: Path) -> str:
    text = str(path)
    if text.startswith("\\\\?\\"):
        return text
    if text.startswith("\\\\"):
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


@dataclass
class CheckResult:
    key: str
    title: str
    ok: bool
    detail: str
    action: str = ""
    repairable: bool = False
    extra: dict[str, str] = field(default_factory=dict)
    # ok=批量归正现在就能用；warn=建议加固，不是硬门槛；fail=缺了会打不开或加载不了模型
    level: str = ""

    @property
    def tone(self) -> str:
        if self.level in {"ok", "warn", "fail"}:
            return self.level
        return "ok" if self.ok else "fail"


def _reg_get(root, path: str, name: str):
    try:
        with winreg.OpenKey(root, path) as key:
            value, _typ = winreg.QueryValueEx(key, name)
            return value
    except OSError:
        return None


def check_vcredist() -> CheckResult:
    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\X64"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"),
    )
    version = ""
    installed = False
    for root, path in keys:
        try:
            with winreg.OpenKey(root, path) as key:
                installed_flag, _ = winreg.QueryValueEx(key, "Installed")
                version = str(winreg.QueryValueEx(key, "Version")[0])
                if int(installed_flag) == 1:
                    installed = True
                    break
        except OSError:
            continue
    if not installed:
        return CheckResult(
            "vcredist",
            "Visual C++ 运行库",
            False,
            "未检测到 x64 Visual C++ 2015-2022。Paddle / PyInstaller 程序加载原生库时会失败。",
            "将安装官方 vc_redist.x64.exe（静默）。",
            True,
        )
    # Version looks like v14.51.36247.00
    digits = [int(part) for part in version.lstrip("vV").split(".") if part.isdigit()]
    new_enough = len(digits) >= 2 and (digits[0], digits[1]) >= (VC_MIN_MAJOR, VC_MIN_MINOR)
    if not new_enough:
        return CheckResult(
            "vcredist",
            "Visual C++ 运行库",
            False,
            f"已安装 {version}，但低于建议版本 {VC_MIN_MAJOR}.{VC_MIN_MINOR}。",
            "将覆盖安装官方 VC++ 2015-2022 x64。",
            True,
            {"version": version},
        )
    return CheckResult("vcredist", "Visual C++ 运行库", True, f"已安装 {version}。", extra={"version": version})


def bundled_vcredist() -> Path | None:
    candidate = resource_path("vendor", "vc_redist.x64.exe")
    if candidate.is_file() and candidate.stat().st_size > 1_000_000:
        return candidate
    sidecar = app_dir() / "vendor" / "vc_redist.x64.exe"
    if sidecar.is_file():
        return sidecar
    return None


def install_vcredist(log) -> None:
    installer = bundled_vcredist()
    if installer is None:
        raise RuntimeError("预装包内缺少 vc_redist.x64.exe。")
    log(f"正在安装 Visual C++ 2015-2022 x64：{installer}")
    completed = subprocess.run(
        [str(installer), "/install", "/quiet", "/norestart"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    # 0 = success, 1638 = already installed, 3010 = success reboot required
    if completed.returncode not in {0, 1638, 3010}:
        raise RuntimeError(f"VC++ 安装失败，退出码 {completed.returncode}。{completed.stderr.strip()}")
    log(f"VC++ 安装结束，退出码 {completed.returncode}。")


def check_long_paths() -> CheckResult:
    value = _reg_get(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem", "LongPathsEnabled")
    enabled = int(value or 0) == 1
    if enabled:
        return CheckResult(
            "longpath",
            "Windows 长路径",
            True,
            "已开启，超过 260 字符的模型文件可以被正常打开。",
        )
    return CheckResult(
        "longpath",
        "Windows 长路径",
        True,
        "系统长路径未开，但不是启动批量归正的硬条件。当前文件夹路径够短、文件又齐全时，可以照常用。",
        "发给别人或解压到桌面深层中文目录时，ZIP 可能悄悄丢文件。一键配置会打开长路径作为保险。",
        True,
        level="warn",
    )


def enable_long_paths(log) -> None:
    log("正在开启 Windows 长路径支持…")
    with winreg.OpenKey(
        winreg.HKEY_LOCAL_MACHINE,
        r"SYSTEM\CurrentControlSet\Control\FileSystem",
        0,
        winreg.KEY_SET_VALUE,
    ) as key:
        winreg.SetValueEx(key, "LongPathsEnabled", 0, winreg.REG_DWORD, 1)
    log("已写入 HKLM\\...\\FileSystem\\LongPathsEnabled = 1")


def check_webview2() -> CheckResult:
    keys = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"),
    )
    for root, path in keys:
        pv = _reg_get(root, path, "pv")
        if pv:
            return CheckResult("webview2", "WebView2 运行时", True, f"已安装 {pv}。批量归正的 Qt WebEngine 界面依赖它。")
    return CheckResult(
        "webview2",
        "WebView2 运行时",
        False,
        "未检测到 Microsoft Edge WebView2。批量归正主界面（Qt WebEngine）可能打不开。",
        "将下载并安装 Evergreen 引导包。",
        True,
    )


def install_webview2(log) -> None:
    log("正在下载 WebView2 Evergreen 引导包…")
    fd, temp_name = tempfile.mkstemp(prefix="MicrosoftEdgeWebview2Setup-", suffix=".exe")
    os.close(fd)
    target = Path(temp_name)
    try:
        urllib.request.urlretrieve(WEBVIEW2_BOOTSTRAP, target)
        log(f"已下载 {target.stat().st_size} 字节，开始安装…")
        completed = subprocess.run(
            [str(target), "/silent", "/install"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if completed.returncode not in {0, 3010}:
            raise RuntimeError(f"WebView2 安装失败，退出码 {completed.returncode}。")
        log(f"WebView2 安装结束，退出码 {completed.returncode}。")
    finally:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass


def _looks_like_deskew_root(path: Path) -> bool:
    names = {item.name.casefold() for item in path.iterdir()} if path.is_dir() else set()
    if "批量归正.exe".casefold() in names or "批量归正.zhcore.exe".casefold() in names:
        return True
    return (path / "_internal" / "runtime" / RUNTIME_NAME / "python.exe").is_file()


def discover_deskew_roots() -> list[Path]:
    here = app_dir()
    roaming = Path(os.environ.get("APPDATA", "")) / VENDOR / PRODUCT / "MiniApps" / "批量归正"
    dropbox = Path.home() / "Dropbox" / "项目" / "MiniApps" / "批量归正"
    candidates = [
        here,
        here.parent,
        here / "批量归正",
        here.parent / "批量归正",
        roaming,
        dropbox / "src" / "vendor" / "runtime" / RUNTIME_NAME,
        dropbox,
    ]
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in candidates:
        try:
            path = raw.resolve()
        except OSError:
            path = raw
        if path in seen or not path.exists():
            continue
        seen.add(path)
        if path.name.casefold() == RUNTIME_NAME and (path / "python.exe").is_file():
            # vendor runtime directory itself
            found.append(path)
            continue
        if _looks_like_deskew_root(path):
            found.append(path)
    return found


def runtime_candidates(deskew_roots: list[Path]) -> list[Path]:
    out: list[Path] = []
    for root in deskew_roots:
        if root.name.casefold() == RUNTIME_NAME and (root / "python.exe").is_file():
            out.append(root)
            continue
        for rel in (
            Path("_internal") / "runtime" / RUNTIME_NAME,
            Path("src") / "vendor" / "runtime" / RUNTIME_NAME,
            Path("runtime") / RUNTIME_NAME,
            Path("vendor") / "runtime" / RUNTIME_NAME,
        ):
            candidate = root / rel
            if (candidate / "python.exe").is_file():
                out.append(candidate)
    # already installed shared copies
    for shared in (preferred_runtime_root(), fallback_runtime_root()):
        if (shared / "python.exe").is_file():
            out.append(shared)
    unique: list[Path] = []
    seen: set[Path] = set()
    for item in out:
        try:
            resolved = item.resolve()
        except OSError:
            resolved = item
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(resolved)
    return unique


def model_candidates(deskew_roots: list[Path]) -> list[Path]:
    out: list[Path] = []
    rels = (
        Path("_internal") / "zt_practice_workbench" / "assets" / "models" / MODEL_NAME,
        Path("src") / "zt_practice_workbench" / "assets" / "models" / MODEL_NAME,
        Path("src") / "vendor" / "models" / MODEL_NAME,
        Path("vendor") / "models" / MODEL_NAME,
        Path("models") / MODEL_NAME,
    )
    for root in deskew_roots:
        if root.name == MODEL_NAME and (root / "inference.pdiparams").is_file():
            out.append(root)
            continue
        for rel in rels:
            candidate = root / rel
            if (candidate / "inference.pdiparams").is_file():
                out.append(candidate)
    for shared in (preferred_model_root(), fallback_model_root()):
        if (shared / "inference.pdiparams").is_file():
            out.append(shared)
    unique: list[Path] = []
    seen: set[Path] = set()
    for item in out:
        try:
            resolved = item.resolve()
        except OSError:
            resolved = item
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(resolved)
    return unique


CRITICAL_RUNTIME_FILES = (
    "python.exe",
    "python312.dll",
    "vcruntime140.dll",
    "Lib/site-packages/paddle/__init__.py",
    "Lib/site-packages/paddle/libs/mklml.dll",
    "Lib/site-packages/paddle/libs/mkldnn.dll",
    "Lib/site-packages/paddleocr/__init__.py",
    "Lib/site-packages/numpy/__init__.py",
    "Lib/site-packages/PIL/__init__.py",
)


def inspect_runtime(runtime_root: Path) -> tuple[bool, str, dict[str, str]]:
    missing = [rel for rel in CRITICAL_RUNTIME_FILES if not (runtime_root / rel).is_file()]
    extra = {"path": str(runtime_root), "missing": ", ".join(missing)}
    if missing:
        return False, f"运行时不完整，缺少：{', '.join(missing)}", extra
    return True, f"运行时文件齐全：{runtime_root}", extra


def inspect_model(model_root: Path) -> tuple[bool, str, dict[str, str]]:
    required = ("inference.pdiparams", "inference.json")
    missing = [name for name in required if not (model_root / name).is_file()]
    extra = {"path": str(model_root), "missing": ", ".join(missing)}
    if missing:
        return False, f"模型不完整，缺少：{', '.join(missing)}", extra
    size = (model_root / "inference.pdiparams").stat().st_size
    return True, f"模型文件齐全（pdiparams {size // 1024} KB）：{model_root}", extra


def check_os_arch() -> CheckResult:
    is_64 = sys.maxsize > 2**32
    return CheckResult(
        "arch",
        "64 位 Windows",
        is_64,
        "当前是 64 位进程，与内置 PaddleOCR 运行时匹配。" if is_64 else "当前不是 64 位 Windows。批量归正只提供 x64 运行时。",
    )


def check_avx() -> CheckResult:
    available = True
    detail = "处理器支持 AVX，Paddle CPU 推理可以加载。"
    try:
        if ctypes is not None:
            available = bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(39))
            if not available:
                detail = "处理器未报告 AVX。Paddle 3.x CPU 版通常无法加载模型。"
    except Exception:
        detail = "无法检测 AVX，将在 Paddle 自检中确认。"
    return CheckResult("avx", "CPU AVX 指令", available, detail)


def check_deskew_package() -> CheckResult:
    roots = [item for item in discover_deskew_roots() if item.name.casefold() != RUNTIME_NAME]
    if not roots:
        return CheckResult(
            "package",
            "批量归正程序包",
            False,
            "没有找到「批量归正」文件夹。请把本工具放进该文件夹，或与它放在同一层 MiniApps 目录。",
            "放好程序包后再点一键配置。",
        )
    root = roots[0]
    exe = root / "批量归正.exe"
    core = root / "批量归正.zhcore.exe"
    worker = root / "_internal" / "zt_practice_workbench" / "core" / "image_orientation_worker.py"
    py_dll = root / "_internal" / "python314.dll"
    missing = []
    if not exe.is_file() and not core.is_file():
        missing.append("批量归正.exe / .zhcore.exe")
    if not py_dll.is_file():
        missing.append("_internal/python314.dll")
    if not worker.is_file():
        missing.append("image_orientation_worker.py")
    if missing:
        return CheckResult(
            "package",
            "批量归正程序包",
            False,
            f"找到目录 {root}，但缺少：{', '.join(missing)}。ZIP 可能没解压完整。",
            "请用 7-Zip 重新解压到较短路径，例如 D:\\Tools\\批量归正。",
            extra={"path": str(root)},
        )
    return CheckResult("package", "批量归正程序包", True, f"程序包完整：{root}", extra={"path": str(root)})


def check_runtime() -> CheckResult:
    roots = discover_deskew_roots()
    runtimes = runtime_candidates(roots)
    shared = preferred_runtime_root()
    if (shared / "python.exe").is_file():
        ok, detail, extra = inspect_runtime(shared)
        return CheckResult("runtime", "PaddleOCR 便携运行时", ok, detail, "" if ok else "将重新复制到短路径。", not ok, extra)
    if runtimes:
        best = runtimes[0]
        ok, detail, extra = inspect_runtime(best)
        prefix_len = len(str(best))
        if ok:
            return CheckResult(
                "runtime",
                "PaddleOCR 便携运行时",
                True,
                f"{detail} 批量归正已在用这份运行时，所以现在能打开、能加载模型。",
                f"一键配置仍可复制到更短的 {shared}，避免以后换目录或发给同事时踩 260 字符限制。当前前缀 {prefix_len} 字符。",
                True,
                extra,
                level="warn" if prefix_len > 90 else "",
            )
        return CheckResult(
            "runtime",
            "PaddleOCR 便携运行时",
            False,
            detail + " 常见原因是 ZIP 解压时路径超长，文件被跳过。",
            "请把文件夹放到更短的路径（如 D:\\Tools\\批量归正）后重试，或用 7-Zip 重新解压。",
            False,
            extra,
        )
    return CheckResult(
        "runtime",
        "PaddleOCR 便携运行时",
        False,
        "未找到 paddleocr-py312。请把本程序放在「批量归正」文件夹内，或与它放在同一层 MiniApps 目录。",
        "放置好批量归正后再点一键配置。",
        False,
    )


def check_model() -> CheckResult:
    roots = discover_deskew_roots()
    models = model_candidates(roots)
    shared = preferred_model_root()
    if (shared / "inference.pdiparams").is_file():
        ok, detail, extra = inspect_model(shared)
        return CheckResult("model", "PP-LCNet 方向模型", ok, detail, "" if ok else "将重新复制模型。", not ok, extra)
    if models:
        best = models[0]
        ok, detail, extra = inspect_model(best)
        if ok:
            return CheckResult(
                "model",
                "PP-LCNet 方向模型",
                True,
                f"{detail} 批量归正已在用这份内置模型。",
                f"一键配置可再复制到 {shared}，避免中文路径让 Paddle 原生层打不开文件。",
                True,
                extra,
                level="warn",
            )
        return CheckResult("model", "PP-LCNet 方向模型", False, detail, "请重新解压完整的批量归正文件夹。", False, extra)
    return CheckResult("model", "PP-LCNet 方向模型", False, "未找到 PP-LCNet_x1_0_doc_ori。", "请确认批量归正文件夹完整。", False)


def _copy_tree(source: Path, dest: Path, log) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    log(f"正在复制 {source} → {dest}")
    # robocopy is more reliable for large trees and long paths on Windows.
    completed = subprocess.run(
        [
            "robocopy",
            win_long(source).removeprefix("\\\\?\\") if not str(source).startswith("\\\\") else str(source),
            str(dest),
            "/E",
            "/COPY:DAT",
            "/R:1",
            "/W:1",
            "/NFL",
            "/NDL",
            "/NJH",
            "/NJS",
            "/NP",
        ],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    # robocopy: 0-7 are success/extra/mismatch codes; >=8 is failure
    if completed.returncode >= 8:
        log("robocopy 失败，改用 Python 复制…")
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(source, dest, dirs_exist_ok=True)
    log(f"复制结束，robocopy 退出码 {completed.returncode}")


def install_runtime(log) -> Path:
    roots = discover_deskew_roots()
    sources = [item for item in runtime_candidates(roots) if item != preferred_runtime_root()]
    if not sources:
        # maybe only preferred exists but incomplete
        sources = runtime_candidates(roots)
    if not sources:
        raise RuntimeError("没有可复制的 PaddleOCR 运行时。")
    source = sources[0]
    dest = preferred_runtime_root() if is_admin() else fallback_runtime_root()
    ok, detail, _extra = inspect_runtime(source)
    if not ok:
        raise RuntimeError(detail)
    if dest.resolve() != source.resolve():
        _copy_tree(source, dest, log)
    ok, detail, _extra = inspect_runtime(dest)
    if not ok:
        raise RuntimeError("复制后运行时仍不完整：" + detail)
    log(detail)
    return dest


def install_model(log) -> Path:
    roots = discover_deskew_roots()
    sources = [item for item in model_candidates(roots) if item != preferred_model_root()]
    if not sources:
        sources = model_candidates(roots)
    if not sources:
        raise RuntimeError("没有可复制的 PP-LCNet 模型。")
    source = sources[0]
    dest = preferred_model_root() if is_admin() else fallback_model_root()
    ok, detail, _extra = inspect_model(source)
    if not ok:
        raise RuntimeError(detail)
    dest.mkdir(parents=True, exist_ok=True)
    for item in source.iterdir():
        if item.is_file():
            shutil.copy2(item, dest / item.name)
            log(f"已复制模型文件 {item.name}")
    ok, detail, _extra = inspect_model(dest)
    if not ok:
        raise RuntimeError("复制后模型仍不完整：" + detail)
    return dest


def _set_env(scope: str, name: str, value: str) -> None:
    root = winreg.HKEY_LOCAL_MACHINE if scope == "machine" else winreg.HKEY_CURRENT_USER
    path = (
        r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
        if scope == "machine"
        else r"Environment"
    )
    access = winreg.KEY_SET_VALUE
    with winreg.OpenKey(root, path, 0, access) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_EXPAND_SZ, value)


def broadcast_environment() -> None:
    if ctypes is None:
        return
    HWND_BROADCAST = 0xFFFF
    WM_SETTINGCHANGE = 0x001A
    SMTO_ABORTIFHUNG = 0x0002
    result = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST,
        WM_SETTINGCHANGE,
        0,
        "Environment",
        SMTO_ABORTIFHUNG,
        5000,
        ctypes.byref(result),
    )


def write_env_vars(runtime_python: Path, model_dir: Path, log) -> None:
    values = {
        ENV_PYTHON: str(runtime_python),
        ENV_MODEL: str(model_dir),
        ENV_PADDLE_CHECK: "True",
    }
    scope = "machine" if is_admin() else "user"
    for name, value in values.items():
        _set_env(scope, name, value)
        os.environ[name] = value
        log(f"已写入 {scope} 环境变量 {name}")
    marker = (preferred_runtime_root() if is_admin() else fallback_runtime_root()).parent / "env.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            {
                "python": str(runtime_python),
                "model_dir": str(model_dir),
                "version": APP_VERSION,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    log(f"已写入运行时标记 {marker}")
    broadcast_environment()


def probe_paddle(runtime_python: Path, log) -> CheckResult:
    if not runtime_python.is_file():
        return CheckResult("probe", "PaddleOCR 自检", False, f"找不到解释器：{runtime_python}")
    env = os.environ.copy()
    for dangerous in ("PYTHONHOME", "PYTHONPATH", "PYTHONUSERBASE"):
        env.pop(dangerous, None)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env[ENV_PADDLE_CHECK] = "True"
    root = runtime_python.parent
    extras = [str(root), str(root / "DLLs")]
    paddle_libs = root / "Lib" / "site-packages" / "paddle" / "libs"
    if paddle_libs.is_dir():
        extras.append(str(paddle_libs))
    env["PATH"] = os.pathsep.join([*extras, env.get("PATH", "")])
    code = (
        "import json,sys\n"
        "try:\n"
        " import numpy, PIL, paddle, paddleocr\n"
        " print(json.dumps({'ok':True,'py':sys.version.split()[0],"
        "'paddle':str(getattr(paddle,'__version__','')),"
        "'ocr':str(getattr(paddleocr,'__version__','')),"
        "'numpy':str(getattr(numpy,'__version__','')),"
        "'has_cls':hasattr(paddleocr,'DocImgOrientationClassification')},"
        "ensure_ascii=False))\n"
        "except Exception as e:\n"
        " print(json.dumps({'ok':False,'err':type(e).__name__+': '+str(e)},ensure_ascii=False))\n"
    )
    log(f"正在用 {runtime_python} 做 PaddleOCR 导入自检…")
    try:
        completed = subprocess.run(
            [str(runtime_python), "-c", code],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
            cwd=str(root),
            env=env,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except Exception as exc:  # noqa: BLE001
        return CheckResult("probe", "PaddleOCR 自检", False, f"启动运行时失败：{exc}")
    raw = (completed.stdout or "").strip().splitlines()
    payload = {}
    if raw:
        try:
            payload = json.loads(raw[-1])
        except json.JSONDecodeError:
            payload = {"ok": False, "err": raw[-1][:400]}
    if payload.get("ok") and payload.get("has_cls"):
        detail = (
            f"导入成功。Python {payload.get('py')}，"
            f"Paddle {payload.get('paddle')}，PaddleOCR {payload.get('ocr')}。"
        )
        log(detail)
        return CheckResult("probe", "PaddleOCR 自检", True, detail, extra={str(k): str(v) for k, v in payload.items()})
    err = payload.get("err") or (completed.stderr or "").strip() or f"退出码 {completed.returncode}"
    log(f"自检失败：{err}")
    return CheckResult(
        "probe",
        "PaddleOCR 自检",
        False,
        f"运行时在本机加载失败：{err}",
        "通常是 VC++ 未装好、运行时被杀毒隔离，或解压不完整。",
        False,
        {"error": str(err)},
    )


def write_report(results: list[CheckResult], dest_dir: Path | None = None) -> Path:
    dest_dir = dest_dir or (program_data_root() if is_admin() else local_data_root()) / "EnvPreload"
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / "last-report.json"
    payload = {
        "app": APP_TITLE,
        "version": APP_VERSION,
        "admin": is_admin(),
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "results": [
            {
                "key": item.key,
                "title": item.title,
                "ok": item.ok,
                "detail": item.detail,
                "action": item.action,
                "extra": item.extra,
            }
            for item in results
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def collect_status() -> list[CheckResult]:
    results = [
        CheckResult(
            "admin",
            "管理员权限",
            True,
            "已获得管理员权限，一键配置可以改系统项。"
            if is_admin()
            else "批量归正本身不需要管理员。只有点「一键配置」去装 VC++、开长路径、写入 ProgramData 时才要提权。",
            "" if is_admin() else "现在可以照常使用批量归正。需要加固时再点一键配置并同意提权。",
            not is_admin(),
            level="" if is_admin() else "warn",
        ),
        check_os_arch(),
        check_avx(),
        check_vcredist(),
        check_long_paths(),
        check_webview2(),
        check_deskew_package(),
        check_runtime(),
        check_model(),
    ]
    runtime = preferred_runtime_root() / "python.exe"
    if not runtime.is_file():
        runtime = fallback_runtime_root() / "python.exe"
    if not runtime.is_file():
        found = runtime_candidates(discover_deskew_roots())
        if found:
            runtime = found[0] / "python.exe"
    if runtime.is_file():
        results.append(probe_paddle(runtime, lambda _msg: None))
    else:
        results.append(CheckResult("probe", "PaddleOCR 自检", False, "还没有可用的 python.exe，先完成运行时预装。"))
    return results


def apply_install(log, want_webview2: bool) -> list[CheckResult]:
    if not is_admin():
        log("未处于管理员权限，正在申请提权…")
        relaunch_as_admin()
        raise SystemExit(0)

    results: list[CheckResult] = [
        CheckResult("admin", "管理员权限", True, "已使用管理员权限完成配置。"),
        check_os_arch(),
        check_avx(),
        check_deskew_package(),
    ]
    vc = check_vcredist()
    if not vc.ok:
        install_vcredist(log)
        vc = check_vcredist()
    results.append(vc)

    longpath = check_long_paths()
    if not longpath.ok:
        enable_long_paths(log)
        longpath = check_long_paths()
    results.append(longpath)

    webview = check_webview2()
    if want_webview2 and not webview.ok:
        try:
            install_webview2(log)
            webview = check_webview2()
        except Exception as exc:  # noqa: BLE001
            log(f"WebView2 安装未完成：{exc}")
            webview = CheckResult("webview2", "WebView2 运行时", False, str(exc))
    results.append(webview)

    runtime_dir = install_runtime(log)
    model_dir = install_model(log)
    write_env_vars(runtime_dir / "python.exe", model_dir, log)
    runtime_ok, runtime_detail, runtime_extra = inspect_runtime(runtime_dir)
    model_ok, model_detail, model_extra = inspect_model(model_dir)
    results.append(CheckResult("runtime", "批量归正 Paddle 运行时", runtime_ok, runtime_detail, extra=runtime_extra))
    results.append(CheckResult("model", "PP-LCNet 方向模型", model_ok, model_detail, extra=model_extra))
    results.append(probe_paddle(runtime_dir / "python.exe", log))
    report = write_report(results)
    log(f"报告已写入 {report}")
    return results


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

COLORS = {
    "bg": "#F1F5F9",
    "header": "#0F766E",
    "header_deep": "#115E59",
    "card": "#FFFFFF",
    "border": "#CBD5E1",
    "text": "#0F172A",
    "muted": "#64748B",
    "ok": "#15803D",
    "ok_bg": "#DCFCE7",
    "bad": "#B91C1C",
    "bad_bg": "#FEE2E2",
    "warn": "#B45309",
    "warn_bg": "#FEF3C7",
    "primary": "#0F766E",
    "primary_hover": "#0D9488",
}


class App(Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"{APP_TITLE}  v{APP_VERSION}")
        self.geometry("960x720")
        self.minsize(860, 640)
        self.configure(bg=COLORS["bg"])
        self.results: list[CheckResult] = []
        self.busy = False
        self.install_webview = BooleanVar(value=True)
        self.status_var = StringVar(value="正在检测本机环境…")
        self._build()
        self.after(200, self.start_detect)

    def _build(self) -> None:
        header = Frame(self, bg=COLORS["header"], padx=22, pady=16)
        header.pack(fill="x")
        Label(header, text=APP_TITLE, font=("Microsoft YaHei UI", 20, "bold"), fg="white", bg=COLORS["header"]).pack(anchor="w")
        Label(
            header,
            text="检测并一次性配齐批量归正所需环境：VC++、长路径、WebView2、PaddleOCR 运行时和 PP-LCNet 模型。",
            font=("Microsoft YaHei UI", 10),
            fg="#CCFBF1",
            bg=COLORS["header"],
        ).pack(anchor="w", pady=(6, 0))

        self.btn_install = Label(
            header,
            text="  一键配置全部环境  ",
            font=("Microsoft YaHei UI", 16, "bold"),
            fg=COLORS["header_deep"],
            bg="#ECFDF5",
            padx=18,
            pady=14,
            cursor="hand2",
        )
        self.btn_install.pack(fill="x", pady=(14, 0))
        self.btn_install.bind("<Button-1>", lambda _event: self.start_install())
        self.btn_install.bind("<Enter>", lambda _event: self.btn_install.configure(bg="#D1FAE5"))
        self.btn_install.bind("<Leave>", lambda _event: self.btn_install.configure(bg="#ECFDF5"))

        action = Frame(header, bg=COLORS["header"])
        action.pack(fill="x", pady=(10, 0))
        self.btn_detect = Label(
            action,
            text="  重新检测  ",
            font=("Microsoft YaHei UI", 10, "bold"),
            fg="white",
            bg="#0D9488",
            padx=10,
            pady=6,
            cursor="hand2",
        )
        self.btn_detect.pack(side=LEFT)
        self.btn_detect.bind("<Button-1>", lambda _event: self.start_detect())
        self.chk_webview = Label(
            action,
            text="  ✓ 同时安装 WebView2  ",
            font=("Microsoft YaHei UI", 9),
            fg="#CCFBF1",
            bg=COLORS["header"],
            cursor="hand2",
        )
        self.chk_webview.pack(side=LEFT, padx=(12, 0))
        self.chk_webview.bind("<Button-1>", lambda _event: self._toggle_webview())
        Label(
            action,
            textvariable=self.status_var,
            bg=COLORS["header"],
            fg="#99F6E4",
            font=("Microsoft YaHei UI", 9),
        ).pack(side=RIGHT)

        footer = Frame(self, bg=COLORS["bg"], padx=16, pady=10)
        footer.pack(side="bottom", fill="x")
        Label(footer, text="处理日志", bg=COLORS["bg"], fg=COLORS["muted"], font=("Microsoft YaHei UI", 9)).pack(anchor="w")
        self.log_box = scrolledtext.ScrolledText(
            footer,
            height=8,
            wrap=WORD,
            font=("Consolas", 9),
            bg="#0F172A",
            fg="#E2E8F0",
            insertbackground="white",
            relief="flat",
        )
        self.log_box.pack(fill="x", pady=(4, 0))
        self.log_box.configure(state=DISABLED)

        body = Frame(self, bg=COLORS["bg"], padx=16, pady=8)
        body.pack(fill=BOTH, expand=True)
        self.canvas = Canvas(body, bg=COLORS["bg"], highlightthickness=0)
        self.scroll = Frame(self.canvas, bg=COLORS["bg"])
        self.cards = Frame(self.scroll, bg=COLORS["bg"])
        self.cards.pack(fill="x")
        self._canvas_window = self.canvas.create_window((0, 0), window=self.scroll, anchor="nw")
        self.canvas.pack(fill=BOTH, expand=True)
        self.scroll.bind("<Configure>", self._on_scroll_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self._on_mousewheel)

    def _toggle_webview(self) -> None:
        self.install_webview.set(not self.install_webview.get())
        mark = "✓" if self.install_webview.get() else "○"
        self.chk_webview.configure(text=f"  {mark} 同时安装 WebView2  ")

    def _on_scroll_configure(self, _event) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._canvas_window, width=event.width)

    def _on_mousewheel(self, event) -> None:
        self.canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    def log(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {message}\n"

        def _append() -> None:
            self.log_box.configure(state=NORMAL)
            self.log_box.insert(END, line)
            self.log_box.see(END)
            self.log_box.configure(state=DISABLED)

        self.after(0, _append)

    def render_cards(self, results: list[CheckResult]) -> None:
        for child in self.cards.winfo_children():
            child.destroy()
        columns = 2
        for index, item in enumerate(results):
            row, col = divmod(index, columns)
            tone = item.tone
            if tone == "warn":
                bg, fg, badge = COLORS["warn_bg"], COLORS["warn"], "建议加固"
            elif tone == "fail":
                bg, fg, badge = COLORS["bad_bg"], COLORS["bad"], "必须处理"
            else:
                bg, fg, badge = COLORS["ok_bg"], COLORS["ok"], "已就绪"
            card = Frame(self.cards, bg=COLORS["card"], highlightbackground=COLORS["border"], highlightthickness=1, padx=12, pady=10)
            card.grid(row=row, column=col, sticky="nsew", padx=4, pady=4)
            top = Frame(card, bg=COLORS["card"])
            top.pack(fill="x")
            Label(top, text=item.title, bg=COLORS["card"], fg=COLORS["text"], font=("Microsoft YaHei UI", 11, "bold")).pack(
                side=LEFT
            )
            Label(top, text=f"  {badge}  ", bg=bg, fg=fg, font=("Microsoft YaHei UI", 9, "bold")).pack(side=RIGHT)
            Label(
                card,
                text=item.detail,
                bg=COLORS["card"],
                fg=COLORS["muted"],
                font=("Microsoft YaHei UI", 9),
                wraplength=400,
                justify="left",
            ).pack(anchor="w", pady=(6, 0))
            if item.action and tone != "ok":
                Label(
                    card,
                    text=item.action,
                    bg=COLORS["card"],
                    fg=COLORS["header_deep"],
                    font=("Microsoft YaHei UI", 9),
                    wraplength=400,
                    justify="left",
                ).pack(anchor="w", pady=(4, 0))
        for col in range(columns):
            self.cards.grid_columnconfigure(col, weight=1)

    def set_busy(self, busy: bool, status: str) -> None:
        self.busy = busy
        self.status_var.set(status)
        self.btn_install.configure(
            text="  正在配置，请稍候…  " if busy else "  一键配置全部环境  ",
            cursor="arrow" if busy else "hand2",
            bg="#A7F3D0" if busy else "#ECFDF5",
        )
        self.btn_detect.configure(cursor="arrow" if busy else "hand2")

    def start_detect(self) -> None:
        if self.busy:
            return
        self.set_busy(True, "正在检测…")
        self.log("—— 开始检测 ——")

        def work() -> None:
            try:
                results = collect_status()
                self.results = results
                ok_count = sum(1 for item in results if item.ok)
                self.after(0, lambda: self.render_cards(results))
                fail_count = sum(1 for item in results if item.tone == "fail")
                warn_count = sum(1 for item in results if item.tone == "warn")
                summary = f"检测完成：{ok_count}/{len(results)} 项可用"
                if fail_count:
                    summary += f"，{fail_count} 项必须处理"
                elif warn_count:
                    summary += f"，{warn_count} 项建议加固"
                self.after(0, lambda: self.set_busy(False, summary))
                for item in results:
                    tag = {"ok": "OK", "warn": "建议", "fail": "必须"}.get(item.tone, "?")
                    self.log(f"{tag}  {item.title}：{item.detail}")
            except Exception as exc:  # noqa: BLE001
                self.log(f"检测失败：{exc}")
                self.after(0, lambda: self.set_busy(False, "检测失败"))

        threading.Thread(target=work, daemon=True).start()

    def start_install(self) -> None:
        if self.busy:
            return
        if not is_admin():
            if messagebox.askyesno(APP_TITLE, "配置环境需要管理员权限，以便安装 VC++、开启长路径并把模型运行时放到 ProgramData。\n\n现在申请管理员权限？"):
                try:
                    relaunch_as_admin()
                    self.destroy()
                except Exception as exc:  # noqa: BLE001
                    messagebox.showerror(APP_TITLE, str(exc))
            return
        self.set_busy(True, "正在配置环境…")
        self.log("—— 开始一键配置 ——")
        want_webview2 = bool(self.install_webview.get())

        def work() -> None:
            try:
                results = apply_install(self.log, want_webview2)
                self.results = results
                failed = [item for item in results if not item.ok]
                self.after(0, lambda: self.render_cards(results))
                if failed:
                    self.after(0, lambda: self.set_busy(False, f"配置完成，但仍有 {len(failed)} 项未就绪"))
                    self.after(
                        0,
                        lambda: messagebox.showwarning(APP_TITLE, "环境配置已执行，但仍有项目未通过。请查看日志后处理。"),
                    )
                else:
                    self.after(0, lambda: self.set_busy(False, "环境已就绪，可以打开批量归正"))
                    self.after(
                        0,
                        lambda: messagebox.showinfo(
                            APP_TITLE,
                            "批量归正所需环境已全部配置完成。\n\n请关闭本窗口，重新打开「批量归正」。\n模型运行时已放到短路径，不再依赖解压目录是否超长。",
                        ),
                    )
            except SystemExit:
                self.after(0, self.destroy)
            except Exception as exc:  # noqa: BLE001
                self.log(f"配置失败：{exc}")
                self.after(0, lambda: self.set_busy(False, "配置失败"))
                self.after(0, lambda: messagebox.showerror(APP_TITLE, str(exc)))

        threading.Thread(target=work, daemon=True).start()


def main() -> int:
    if "--elevate" in sys.argv and not is_admin():
        relaunch_as_admin()
        return 0
    if "--detect" in sys.argv:
        results = collect_status()
        payload = [
            {"key": item.key, "title": item.title, "ok": item.ok, "detail": item.detail}
            for item in results
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if all(item.ok for item in results if item.key not in {"admin"}) else 1
    app = App()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
