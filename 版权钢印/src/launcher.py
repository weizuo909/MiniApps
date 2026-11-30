# -*- coding: utf-8 -*-
"""
钢印启动器模式：
  若当前 exe 同目录存在「同名.zhstamp.json」，则启动原程序并附着水印。

注意：
- 原程序若是 PyInstaller onefile，引导进程会很快退出，真实窗口在子进程；
  必须跟踪窗口所属 PID，不能只 wait 父进程。
- 水印用 Win32 分层窗，点击穿透，不改业务程序本身。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Optional, Set

from stamp_engine import find_config_for_exe, load_config
from watermark_overlay import (
    WatermarkOverlay,
    WatermarkStyle,
    _is_candidate_window,
    enable_dpi_awareness,
    enum_top_level_windows,
    find_main_window,
    get_window_area,
    get_window_pid,
    get_window_text,
    is_shell_or_system_window,
    process_tree_alive,
    process_tree_pids,
    user32,
)


def _config_path_beside_self() -> Optional[Path]:
    if getattr(sys, "frozen", False):
        self_path = Path(sys.executable).resolve()
    else:
        self_path = Path(sys.argv[0]).resolve()
    return find_config_for_exe(self_path)


def _read_operation_id(folder: Path) -> str:
    """读取旁路 product.json 的 operation_id，供共用壳小程序认身份。

    专用入口（如批量归正 deskew_legacy）可在 product.json 设
    ``"inject_operation": false`` 禁止注入，避免 argparse 因未知参数秒退。
    """
    candidates = (
        folder / "product.json",
        folder / "_internal" / "product.json",
        folder / "src" / "product.json",
    )
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if data.get("inject_operation") in (False, 0, "false", "0", "no"):
            return ""
        value = str(data.get("operation_id", "")).strip()
        if value:
            return value
    return ""


def _ensure_operation_arg(args: list[str], operation_id: str) -> list[str]:
    if not operation_id:
        return list(args)
    for i, arg in enumerate(args):
        if arg == "--operation" or arg.startswith("--operation="):
            return list(args)
        # 兼容 "--operation value" 已存在
        if arg == "--operation" and i + 1 < len(args):
            return list(args)
    return ["--operation", operation_id, *args]


def _build_core_env(
    *,
    original_name: str,
    launcher_path: str,
    core_path: str,
    operation_id: str,
) -> dict[str, str]:
    """给业务 core 传入钢印身份信息；不改 sys.executable，但可避免认名失败。"""
    env = os.environ.copy()
    env["ZHSTAMP"] = "1"
    env["ZHSTAMP_ORIGINAL_NAME"] = original_name
    env["ZHSTAMP_ORIGINAL_EXE"] = launcher_path
    env["ZHSTAMP_CORE_EXE"] = core_path
    if operation_id:
        env["ZHSTAMP_OPERATION_ID"] = operation_id
        env["ZT_TOOLBOX_OPERATION"] = operation_id
    return env


def is_launcher_mode() -> bool:
    if "--stamp-gui" in sys.argv:
        return False
    if "--launcher" in sys.argv:
        return True
    cfg = _config_path_beside_self()
    return cfg is not None and cfg.is_file()


def _self_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(sys.argv[0]).resolve().parent


def _message(title: str, text: str, error: bool = True) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10 if error else 0x40)
    except Exception:
        pass


def _debug_log(folder: Path, text: str) -> None:
    try:
        p = folder / "zhstamp_debug.log"
        with p.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + text + "\n")
    except Exception:
        pass


def _pid_alive(pid: int) -> bool:
    if not pid:
        return False
    h = kernel32_open(pid)
    if not h:
        return False
    kernel32_close(h)
    return True


def kernel32_open(pid: int):
    return __import__("ctypes").windll.kernel32.OpenProcess(0x1000, False, int(pid))


def kernel32_close(h) -> None:
    __import__("ctypes").windll.kernel32.CloseHandle(h)


def _collect_pids(root_pid: int, known: Set[int]) -> Set[int]:
    known.add(int(root_pid))
    try:
        known |= process_tree_pids(root_pid)
    except Exception:
        pass
    return known


def _title_matches(title: str, title_hint: str) -> bool:
    """业务窗标题匹配；避免过宽的分词误伤。"""
    if not title or not title_hint:
        return False
    t = title.strip()
    hint = title_hint.strip()
    if not t or not hint:
        return False
    if hint in t:
        return True
    # 兼容「某某工具 v1.0」；不再把「工具」拆掉后做松散匹配（易误伤）
    return False


def _find_window_for_app(
    root_pid: int,
    known_pids: Set[int],
    title_hint: str,
    timeout: float,
) -> Optional[int]:
    """
    进程树优先找主窗口。

    重要：标题兜底 *只* 接受 known_pids / 进程树内的窗口。
    绝不能把 Directory Opus / 资源管理器等「标题=文件夹名」的壳窗口
    当成业务程序（这是「文字批量替换工具」钢印看不见的根因之一）。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        _collect_pids(root_pid, known_pids)
        # 1) 按进程树
        hwnd = find_main_window(
            root_pid, timeout=0.35, title_hint=title_hint, include_children=True
        )
        if hwnd and not is_shell_or_system_window(hwnd):
            return hwnd
        # 已知子 PID 再扫一遍（父进程已退出时 tree 可能断）
        for pid in list(known_pids):
            if not _pid_alive(pid):
                continue
            hwnd = find_main_window(
                pid, timeout=0.2, title_hint=title_hint, include_children=True
            )
            if hwnd and not is_shell_or_system_window(hwnd):
                return hwnd
        # 2) 标题兜底：仅 known_pids 内 + 非壳窗口 + 候选尺寸
        if title_hint and known_pids:
            scored: list[tuple[int, int]] = []  # (area, hwnd)
            for h in enum_top_level_windows():
                wpid = get_window_pid(h)
                if wpid not in known_pids:
                    continue
                if is_shell_or_system_window(h) or not _is_candidate_window(h):
                    continue
                t = get_window_text(h)
                if not _title_matches(t, title_hint):
                    continue
                try:
                    area = get_window_area(h)
                except Exception:
                    area = 0
                # 过滤启动期过小的中间窗，降低钢印 rebind 闪烁
                if area < 280 * 180:
                    continue
                scored.append((area, h))
            if scored:
                scored.sort(key=lambda x: x[0], reverse=True)
                return scored[0][1]
        time.sleep(0.12)
    return None


def _wait_stable_app_window(
    root_pid: int,
    known_pids: Set[int],
    title_hint: str,
    *,
    timeout: float,
    stable_for: float = 0.45,
    allow_titleless_fallback: bool = False,
) -> Optional[int]:
    """Wait until the same candidate hwnd stays put briefly before overlay attach."""
    deadline = time.time() + max(0.2, timeout)
    last_hwnd: Optional[int] = None
    stable_since: Optional[float] = None
    while time.time() < deadline:
        hwnd = _find_window_for_app(root_pid, known_pids, title_hint, timeout=0.25)
        if not hwnd and allow_titleless_fallback:
            hwnd = find_main_window(
                root_pid, timeout=0.25, title_hint="", include_children=True
            )
        if hwnd and user32.IsWindow(hwnd) and not is_shell_or_system_window(hwnd):
            now = time.time()
            if hwnd == last_hwnd:
                if stable_since is not None and (now - stable_since) >= stable_for:
                    return hwnd
            else:
                last_hwnd = hwnd
                stable_since = now
        else:
            last_hwnd = None
            stable_since = None
        time.sleep(0.08)
    return last_hwnd if last_hwnd and user32.IsWindow(last_hwnd) else None


def run_launcher() -> int:
    enable_dpi_awareness()
    self_path = (
        Path(sys.executable).resolve()
        if getattr(sys, "frozen", False)
        else Path(sys.argv[0]).resolve()
    )
    folder = self_path.parent
    cfg_path = find_config_for_exe(self_path)
    if not cfg_path or not cfg_path.is_file():
        return 2

    try:
        cfg = load_config(cfg_path)
    except Exception:
        _message("版权钢印启动器", f"配置损坏：\n{cfg_path}")
        return 3

    core = folder / cfg.core
    if not core.is_file():
        cores = list(folder.glob("*.zhcore.exe"))
        if len(cores) == 1:
            core = cores[0]
        else:
            _message(
                "版权钢印启动器",
                f"找不到原程序：\n{core}\n\n请用「版权钢印」还原或重新钢印。",
            )
            return 4

    passthrough = [a for a in sys.argv[1:] if a not in {"--launcher", "--stamp-gui"}]
    original_name = self_path.stem.replace(".zhcore", "")
    operation_id = _read_operation_id(folder)
    passthrough = _ensure_operation_arg(passthrough, operation_id)
    child_env = _build_core_env(
        original_name=original_name,
        launcher_path=str(self_path),
        core_path=str(core),
        operation_id=operation_id,
    )
    _debug_log(
        folder,
        f"start core={core.name} operation={operation_id or '-'} args={passthrough!r}",
    )

    try:
        proc = subprocess.Popen(
            [str(core), *passthrough],
            cwd=str(folder),
            env=child_env,
            close_fds=False,
        )
    except OSError as e:
        _message("版权钢印启动器", f"启动失败：\n{core}\n\n{e}")
        return 5

    root_pid = int(proc.pid)
    known_pids: Set[int] = {root_pid}
    title_hint = original_name

    dens = str(getattr(cfg, "density", None) or "sparse")
    style = WatermarkStyle(
        text=cfg.text,
        opacity=float(cfg.opacity),
        angle=float(cfg.angle),
        font_size=int(cfg.font_size),
        font_family=str(getattr(cfg, "font_family", None) or "微软雅黑"),
        max_marks=2,
        density=dens,
    )
    overlay = WatermarkOverlay(style)

    hwnd = _find_window_for_app(root_pid, known_pids, title_hint, timeout=75.0)
    if not hwnd:
        # 最后一搏：不限制标题（慢 UI / 自定义标题栏）
        hwnd = find_main_window(root_pid, timeout=20.0, title_hint="", include_children=True)
    _debug_log(folder, f"hwnd={hwnd} known={sorted(known_pids)}")

    if hwnd:
        overlay.attach(hwnd)
        gui_pid = get_window_pid(hwnd)
        known_pids.add(gui_pid)
        _debug_log(folder, f"overlay attached gui_pid={gui_pid}")
    else:
        gui_pid = root_pid
        # fail-open：无窗也继续跟进程，不弹错、不提前杀 core
        _debug_log(folder, "no hwnd — watermark skipped (fail-open)")

    current = {"hwnd": hwnd, "gui_pid": gui_pid}

    try:
        # 主窗在则保持水印；主窗一没就立刻 stop，避免水印残留桌面
        idle_rounds = 0
        missing_since: Optional[float] = None
        # 闪屏→主窗 / 重 UI 换窗需要更长宽限
        rebind_grace_s = 8.0
        while True:
            time.sleep(0.2)
            _collect_pids(root_pid, known_pids)

            h = current["hwnd"]
            if h and user32.IsWindow(h):
                missing_since = None
                idle_rounds = 0
                if not overlay._running:
                    # 仅当仍是可见主窗时才重挂
                    if user32.IsWindowVisible(h) and not user32.IsIconic(h):
                        overlay.attach(h)
            else:
                # 主窗已没：马上拆水印
                if overlay._running or overlay._hwnd:
                    try:
                        overlay.stop()
                    except Exception:
                        pass
                if missing_since is None:
                    missing_since = time.time()
                # 短宽限内尝试重绑（PyInstaller 闪屏/子进程换窗）
                elapsed = time.time() - missing_since
                if elapsed <= rebind_grace_s:
                    new_hwnd = _find_window_for_app(
                        root_pid, known_pids, title_hint, timeout=0.35
                    )
                    if new_hwnd and user32.IsWindow(new_hwnd):
                        current["hwnd"] = new_hwnd
                        current["gui_pid"] = get_window_pid(new_hwnd)
                        known_pids.add(current["gui_pid"])
                        overlay.attach(new_hwnd)
                        missing_since = None
                        idle_rounds = 0
                        _debug_log(folder, f"rebind hwnd={new_hwnd}")
                    else:
                        idle_rounds += 1
                else:
                    idle_rounds += 1

            parent_dead = proc.poll() is not None
            any_alive = any(_pid_alive(p) for p in known_pids) or process_tree_alive(
                root_pid
            )
            # 主窗消失超过宽限且找不到新窗：结束水印进程（不必等业务进程完全退出）
            if missing_since is not None and (time.time() - missing_since) > rebind_grace_s:
                if not any_alive or parent_dead or idle_rounds >= 3:
                    break
            if parent_dead and not any_alive and idle_rounds >= 2:
                break
            if parent_dead and idle_rounds >= 20:
                break
    finally:
        overlay.stop()
        _debug_log(folder, "overlay stopped")

    return int(proc.returncode or 0)


def run_launcher_safe() -> int:
    try:
        return run_launcher()
    except Exception:
        err = traceback.format_exc()
        try:
            (_self_dir() / "zhstamp_launcher_error.log").write_text(err, encoding="utf-8")
        except Exception:
            pass
        _message("版权钢印", "钢印启动器异常，详情见 zhstamp_launcher_error.log")
        return 1


def _parse_arg(argv: list[str], name: str, default: str = "") -> str:
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def run_overlay_mode(argv: list[str]) -> int:
    """
    仅挂水印：由 ZhStampStub 在启动 core 后调用。
      --overlay --config path --wait-pid N [--title name] [--wait-timeout SEC]

    fail-open：始终返回 0（找不到窗 / 异常都不拖垮业务程序体感；详情写 zhstamp_debug.log）。
    """
    enable_dpi_awareness()
    cfg_path = Path(_parse_arg(argv, "--config"))
    wait_pid = int(_parse_arg(argv, "--wait-pid", "0") or 0)
    title_hint = _parse_arg(argv, "--title", "")
    try:
        wait_timeout = float(_parse_arg(argv, "--wait-timeout", "90") or 90)
    except ValueError:
        wait_timeout = 90.0
    wait_timeout = max(15.0, min(180.0, wait_timeout))

    if not cfg_path.is_file():
        # 兼容：配置在 wait 进程 exe 旁
        return 0
    if wait_pid <= 0:
        return 0

    try:
        cfg = load_config(cfg_path)
    except Exception:
        return 0

    folder = cfg_path.parent
    _debug_log(
        folder,
        f"overlay mode wait_pid={wait_pid} title={title_hint} timeout={wait_timeout:.0f}s",
    )

    dens = str(getattr(cfg, "density", None) or "sparse")
    style = WatermarkStyle(
        text=cfg.text,
        opacity=float(cfg.opacity),
        angle=float(cfg.angle),
        font_size=int(cfg.font_size),
        font_family=str(getattr(cfg, "font_family", None) or "微软雅黑"),
        max_marks=2,
        density=dens,
    )
    overlay = WatermarkOverlay(style)
    known_pids: Set[int] = {wait_pid}

    # 首轮：进程树 + 标题；二轮：放宽标题；全程不超过 wait_timeout。
    # 首挂前要求同一 hwnd 连续稳定一小段时间，避免挂到启动中间窗再 rebind 造成“多窗闪过”。
    phase1 = min(60.0, wait_timeout * 0.7)
    hwnd = _wait_stable_app_window(
        wait_pid,
        known_pids,
        title_hint,
        timeout=phase1,
        stable_for=0.45,
        allow_titleless_fallback=False,
    )
    if not hwnd:
        hwnd = _wait_stable_app_window(
            wait_pid,
            known_pids,
            title_hint,
            timeout=min(20.0, wait_timeout * 0.25),
            stable_for=0.35,
            allow_titleless_fallback=True,
        )
    _debug_log(folder, f"overlay hwnd={hwnd} known={sorted(known_pids)}")

    if not hwnd:
        # 窗口一直没出来：在剩余超时内继续等（慢 UI / 授权框）
        deadline = time.time() + max(5.0, wait_timeout - phase1)
        while time.time() < deadline and (
            _pid_alive(wait_pid) or process_tree_alive(wait_pid)
        ):
            time.sleep(0.35)
            hwnd = _wait_stable_app_window(
                wait_pid,
                known_pids,
                title_hint,
                timeout=0.9,
                stable_for=0.3,
                allow_titleless_fallback=True,
            )
            if hwnd:
                break
        if not hwnd:
            # fail-open：无窗只记日志，不报错码（core 可能仍在跑或已自行退出）
            _debug_log(folder, "overlay: no window (fail-open, exit 0)")
            return 0

    overlay.attach(hwnd)
    try:
        gui_pid = get_window_pid(hwnd)
        if gui_pid:
            known_pids.add(gui_pid)
    except Exception:
        pass
    current = {"hwnd": hwnd}
    try:
        idle = 0
        missing_since: Optional[float] = None
        # 闪屏→主窗 / 重 UI 换窗需要更长宽限
        rebind_grace_s = 8.0
        while True:
            time.sleep(0.2)
            _collect_pids(wait_pid, known_pids)
            h = current["hwnd"]
            if h and user32.IsWindow(h):
                missing_since = None
                idle = 0
                if not overlay._running:
                    if user32.IsWindowVisible(h) and not user32.IsIconic(h):
                        overlay.attach(h)
            else:
                # 主窗关闭 → 立刻去掉水印（用户可见问题：窗关了印还在）
                if overlay._running or overlay._hwnd:
                    try:
                        overlay.stop()
                    except Exception:
                        pass
                if missing_since is None:
                    missing_since = time.time()
                elapsed = time.time() - missing_since
                if elapsed <= rebind_grace_s:
                    new_hwnd = _find_window_for_app(
                        wait_pid, known_pids, title_hint, timeout=0.45
                    )
                    if not new_hwnd:
                        new_hwnd = find_main_window(
                            wait_pid, timeout=0.35, title_hint="", include_children=True
                        )
                    if new_hwnd and user32.IsWindow(new_hwnd):
                        current["hwnd"] = new_hwnd
                        try:
                            known_pids.add(get_window_pid(new_hwnd))
                        except Exception:
                            pass
                        overlay.attach(new_hwnd)
                        missing_since = None
                        idle = 0
                        _debug_log(folder, f"rebind hwnd={new_hwnd}")
                    else:
                        idle += 1
                else:
                    idle += 1

            alive = (
                _pid_alive(wait_pid)
                or any(_pid_alive(p) for p in known_pids)
                or process_tree_alive(wait_pid)
            )
            # 主窗没了且宽限已过：结束（即使个别子进程短暂残留也不再挂印）
            if missing_since is not None and (time.time() - missing_since) > rebind_grace_s:
                break
            if not alive and idle >= 2:
                break
            if not alive and idle >= 15:
                break
    finally:
        overlay.stop()
        _debug_log(folder, "overlay stopped")
    return 0


def run_overlay_safe(argv: list[str]) -> int:
    """fail-open：任何异常都返回 0，避免叠加进程错误码干扰用户体感。"""
    try:
        return run_overlay_mode(argv)
    except Exception:
        err = traceback.format_exc()
        try:
            folder = _self_dir()
            (folder / "zhstamp_launcher_error.log").write_text(err, encoding="utf-8")
            _debug_log(folder, "overlay exception (fail-open)\n" + err)
        except Exception:
            pass
        return 0
