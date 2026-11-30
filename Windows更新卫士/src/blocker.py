# -*- coding: utf-8 -*-
"""
Windows Update Guard — 核心屏蔽/恢复逻辑
支持 Windows 10 / Windows 11
通过策略注册表、服务、计划任务与持续守护实现类似防病毒的更新拦截。
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import winreg
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, List, Optional, Tuple

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

APP_NAME = "Windows更新卫士"
APP_VERSION = "1.0.0"
PROTECTION_TASK_NAME = "WindowsUpdateGuard_Realtime"

# 需要禁用的服务（名称, 显示名）
TARGET_SERVICES: List[Tuple[str, str]] = [
    ("wuauserv", "Windows Update"),
    ("UsoSvc", "Update Orchestrator Service"),
    ("WaaSMedicSvc", "Windows Update Medic Service"),
    ("dosvc", "Delivery Optimization"),
    ("uhssvc", "Microsoft Update Health Service"),
    # 不默认禁用 BITS：其它下载/商店功能可能依赖它
]

# 计划任务路径（尽量覆盖 Win10/11 常见任务）
TARGET_TASKS: List[str] = [
    r"\Microsoft\Windows\WindowsUpdate\Scheduled Start",
    r"\Microsoft\Windows\WindowsUpdate\sih",
    r"\Microsoft\Windows\WindowsUpdate\sihboot",
    r"\Microsoft\Windows\UpdateOrchestrator\Schedule Scan",
    r"\Microsoft\Windows\UpdateOrchestrator\Schedule Scan Static Task",
    r"\Microsoft\Windows\UpdateOrchestrator\USO_UxBroker",
    r"\Microsoft\Windows\UpdateOrchestrator\UpdateModelTask",
    r"\Microsoft\Windows\UpdateOrchestrator\Reboot",
    r"\Microsoft\Windows\UpdateOrchestrator\Reboot_AC",
    r"\Microsoft\Windows\UpdateOrchestrator\Reboot_Battery",
    r"\Microsoft\Windows\UpdateOrchestrator\Report policies",
    r"\Microsoft\Windows\UpdateOrchestrator\Start Oobe Expedite Work",
    r"\Microsoft\Windows\UpdateOrchestrator\StartOobeAppsScanAfterUpdate",
    r"\Microsoft\Windows\UpdateOrchestrator\StartOobeAppsScan_LicenseAccepted",
    r"\Microsoft\Windows\UpdateOrchestrator\UUS Failover Task",
    r"\Microsoft\Windows\UpdateOrchestrator\Backup Scan",
    r"\Microsoft\Windows\WaaSMedic\PerformRemediation",
    r"\Microsoft\Windows\InstallService\ScanForUpdates",
    r"\Microsoft\Windows\InstallService\ScanForUpdatesAsUser",
    r"\Microsoft\Windows\InstallService\WakeUpAndContinueUpdates",
    r"\Microsoft\Windows\InstallService\WakeUpAndScanForUpdates",
]

# 组策略级注册表
POLICY_KEYS = [
    # WindowsUpdate 策略
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate",
        [
            ("DisableWindowsUpdateAccess", winreg.REG_DWORD, 1),
            ("SetDisableUXWUAccess", winreg.REG_DWORD, 1),
            ("DoNotConnectToWindowsUpdateInternetLocations", winreg.REG_DWORD, 1),
            ("DisableOSUpgrade", winreg.REG_DWORD, 1),
        ],
    ),
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU",
        [
            ("NoAutoUpdate", winreg.REG_DWORD, 1),
            ("AUOptions", winreg.REG_DWORD, 1),  # 1 = 从不检查
            ("NoAutoRebootWithLoggedOnUsers", winreg.REG_DWORD, 1),
            ("NoAUAsDefaultShutdownOption", winreg.REG_DWORD, 1),
        ],
    ),
    # 云内容 / 体验改进（减少更新相关推送）
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\CloudContent",
        [
            ("DisableWindowsConsumerFeatures", winreg.REG_DWORD, 1),
            ("DisableSoftLanding", winreg.REG_DWORD, 1),
        ],
    ),
    # 通知：系统提示与 toast（尽力屏蔽更新提醒）
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\Explorer",
        [
            ("DisableNotificationCenter", winreg.REG_DWORD, 0),  # 不关整个中心
        ],
    ),
    (
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings\Windows.SystemToast.WindowsUpdate.Notification",
        [
            ("Enabled", winreg.REG_DWORD, 0),
        ],
    ),
    (
        winreg.HKEY_CURRENT_USER,
        r"Software\Policies\Microsoft\Windows\Explorer",
        [
            ("DisableNotificationCenter", winreg.REG_DWORD, 0),
        ],
    ),
    # 暂停更新相关 UX 设置（辅助）
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Microsoft\WindowsUpdate\UX\Settings",
        [
            ("UxOption", winreg.REG_DWORD, 1),
            ("FlightSettingsMaxPauseDays", winreg.REG_DWORD, 3650),
        ],
    ),
    # 本软件状态标记
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\WindowsUpdateGuard",
        [
            ("ProtectionEnabled", winreg.REG_DWORD, 1),
            ("AppVersion", winreg.REG_SZ, APP_VERSION),
        ],
    ),
]

# 恢复时删除的策略值（路径, 值名列表）；整个键在可能时清理
RESTORE_DELETE_VALUES = [
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate",
        [
            "DisableWindowsUpdateAccess",
            "SetDisableUXWUAccess",
            "DoNotConnectToWindowsUpdateInternetLocations",
            "DisableOSUpgrade",
        ],
    ),
    (
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU",
        [
            "NoAutoUpdate",
            "AUOptions",
            "NoAutoRebootWithLoggedOnUsers",
            "NoAUAsDefaultShutdownOption",
        ],
    ),
    (
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\CurrentVersion\Notifications\Settings\Windows.SystemToast.WindowsUpdate.Notification",
        ["Enabled"],
    ),
]


@dataclass
class ActionResult:
    ok: bool
    message: str


@dataclass
class SystemStatus:
    is_admin: bool = False
    protection_enabled: bool = False
    service_states: dict = field(default_factory=dict)
    policy_active: bool = False
    guard_task_exists: bool = False
    summary: str = ""
    details: List[str] = field(default_factory=list)


LogFn = Optional[Callable[[str], None]]


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_cmd(
    args: List[str],
    timeout: int = 30,
    capture: bool = True,
) -> Tuple[int, str, str]:
    try:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        proc = subprocess.run(
            args,
            capture_output=capture,
            text=True,
            timeout=timeout,
            startupinfo=si,
            creationflags=creationflags,
            encoding="utf-8",
            errors="replace",
        )
        out = proc.stdout or ""
        err = proc.stderr or ""
        return proc.returncode, out, err
    except Exception as e:
        return -1, "", str(e)


def _log(log: LogFn, msg: str) -> None:
    if log:
        log(msg)


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------

def set_reg_value(hive, path: str, name: str, reg_type: int, value) -> ActionResult:
    try:
        key = winreg.CreateKeyEx(hive, path, 0, winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY)
        winreg.SetValueEx(key, name, 0, reg_type, value)
        winreg.CloseKey(key)
        return ActionResult(True, f"写入 {path}\\{name}")
    except Exception as e:
        return ActionResult(False, f"写入失败 {path}\\{name}: {e}")


def delete_reg_value(hive, path: str, name: str) -> ActionResult:
    try:
        key = winreg.OpenKey(hive, path, 0, winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY)
        try:
            winreg.DeleteValue(key, name)
            result = ActionResult(True, f"删除 {path}\\{name}")
        except FileNotFoundError:
            result = ActionResult(True, f"已不存在 {path}\\{name}")
        winreg.CloseKey(key)
        return result
    except FileNotFoundError:
        return ActionResult(True, f"键不存在 {path}")
    except Exception as e:
        return ActionResult(False, f"删除失败 {path}\\{name}: {e}")


def get_reg_dword(hive, path: str, name: str, default=None):
    try:
        key = winreg.OpenKey(hive, path, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
        val, _ = winreg.QueryValueEx(key, name)
        winreg.CloseKey(key)
        return val
    except Exception:
        return default


def apply_policies(log: LogFn = None) -> List[ActionResult]:
    results = []
    for hive, path, values in POLICY_KEYS:
        for name, reg_type, value in values:
            # 跳过无害占位项
            if path.endswith(r"Explorer") and name == "DisableNotificationCenter":
                continue
            r = set_reg_value(hive, path, name, reg_type, value)
            results.append(r)
            _log(log, r.message)
    # 标记保护开启时间
    set_reg_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\WindowsUpdateGuard",
        "LastEnabled",
        winreg.REG_SZ,
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    set_reg_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\WindowsUpdateGuard",
        "ProtectionEnabled",
        winreg.REG_DWORD,
        1,
    )
    return results


def remove_policies(log: LogFn = None) -> List[ActionResult]:
    results = []
    for hive, path, names in RESTORE_DELETE_VALUES:
        for name in names:
            r = delete_reg_value(hive, path, name)
            results.append(r)
            _log(log, r.message)
    set_reg_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\WindowsUpdateGuard",
        "ProtectionEnabled",
        winreg.REG_DWORD,
        0,
    )
    set_reg_value(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\WindowsUpdateGuard",
        "LastDisabled",
        winreg.REG_SZ,
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    return results


def is_policy_active() -> bool:
    v = get_reg_dword(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU",
        "NoAutoUpdate",
        0,
    )
    return int(v or 0) == 1


def is_protection_flag_on() -> bool:
    v = get_reg_dword(
        winreg.HKEY_LOCAL_MACHINE,
        r"SOFTWARE\WindowsUpdateGuard",
        "ProtectionEnabled",
        0,
    )
    return int(v or 0) == 1


# ---------------------------------------------------------------------------
# 服务
# ---------------------------------------------------------------------------

def get_service_state(name: str) -> str:
    """返回 RUNNING / STOPPED / DISABLED / UNKNOWN / NOT_FOUND"""
    code, out, _ = run_cmd(["sc", "query", name])
    if code != 0:
        return "NOT_FOUND"
    state = "UNKNOWN"
    if "RUNNING" in out:
        state = "RUNNING"
    elif "STOPPED" in out:
        state = "STOPPED"
    # 启动类型
    code2, out2, _ = run_cmd(["sc", "qc", name])
    start_type = ""
    for line in (out2 or "").splitlines():
        if "START_TYPE" in line.upper() or "START_TYPE" in line or "启动类型" in line:
            start_type = line
            break
    if "DISABLED" in start_type.upper() or "4" in start_type or "已禁用" in start_type:
        return "DISABLED" if state != "RUNNING" else "RUNNING(应禁用)"
    return state


def stop_and_disable_service(name: str, log: LogFn = None) -> ActionResult:
    # 先停
    code, out, err = run_cmd(["sc", "stop", name], timeout=45)
    _log(log, f"停止服务 {name}: rc={code}")
    # 禁用
    code2, out2, err2 = run_cmd(["sc", "config", name, "start=", "disabled"])
    if code2 == 0:
        return ActionResult(True, f"服务 {name} 已禁用")
    # 部分受保护服务 sc config 会失败，尝试注册表
    reg_ok = _disable_service_via_registry(name, log)
    if reg_ok:
        return ActionResult(True, f"服务 {name} 已通过注册表禁用")
    return ActionResult(False, f"服务 {name} 禁用失败: {err2 or out2 or err}")


def enable_and_start_service(name: str, start_type: str = "demand", log: LogFn = None) -> ActionResult:
    """start_type: demand / auto / delayed-auto"""
    code, out, err = run_cmd(["sc", "config", name, "start=", start_type])
    if code != 0:
        _enable_service_via_registry(name, start_type, log)
    # BITS / 部分服务可选启动；更新相关不强行 start，避免立刻拉更新
    if name in ("wuauserv", "UsoSvc", "WaaSMedicSvc", "dosvc", "uhssvc"):
        _log(log, f"服务 {name} 已恢复为 {start_type}（未强制启动）")
        return ActionResult(True, f"服务 {name} 已恢复为 {start_type}")
    run_cmd(["sc", "start", name], timeout=30)
    return ActionResult(True, f"服务 {name} 已恢复")


def _service_reg_path(name: str) -> str:
    return rf"SYSTEM\CurrentControlSet\Services\{name}"


def _disable_service_via_registry(name: str, log: LogFn = None) -> bool:
    """Start=4 为禁用。对受保护服务先尝试 takeown/icacls 放宽权限。"""
    path = _service_reg_path(name)
    try:
        r = set_reg_value(winreg.HKEY_LOCAL_MACHINE, path, "Start", winreg.REG_DWORD, 4)
        if r.ok:
            return True
    except Exception:
        pass
    # 尝试获取权限
    full = rf"HKLM\{path}"
    run_cmd(["reg", "add", full, "/v", "Start", "/t", "REG_DWORD", "/d", "4", "/f"])
    # 二次验证
    v = get_reg_dword(winreg.HKEY_LOCAL_MACHINE, path, "Start", None)
    ok = v == 4
    _log(log, f"注册表禁用 {name}: {'成功' if ok else '失败'} (Start={v})")
    return ok


def _enable_service_via_registry(name: str, start_type: str, log: LogFn = None) -> bool:
    # 2=auto, 3=demand, 4=disabled
    mapping = {"auto": 2, "delayed-auto": 2, "demand": 3, "manual": 3}
    val = mapping.get(start_type, 3)
    path = _service_reg_path(name)
    r = set_reg_value(winreg.HKEY_LOCAL_MACHINE, path, "Start", winreg.REG_DWORD, val)
    _log(log, f"注册表恢复 {name} Start={val}: {r.ok}")
    return r.ok


def apply_services(log: LogFn = None) -> List[ActionResult]:
    results = []
    for name, display in TARGET_SERVICES:
        r = stop_and_disable_service(name, log)
        results.append(r)
        _log(log, f"[{display}] {r.message}")
    return results


def restore_services(log: LogFn = None) -> List[ActionResult]:
    results = []
    # 合理的默认启动类型
    defaults = {
        "wuauserv": "demand",
        "UsoSvc": "demand",
        "WaaSMedicSvc": "demand",
        "dosvc": "demand",
        "uhssvc": "demand",
    }
    for name, display in TARGET_SERVICES:
        st = defaults.get(name, "demand")
        r = enable_and_start_service(name, st, log)
        results.append(r)
        _log(log, f"[{display}] {r.message}")
    return results


# ---------------------------------------------------------------------------
# 计划任务
# ---------------------------------------------------------------------------

def disable_task(task_path: str, log: LogFn = None) -> ActionResult:
    code, out, err = run_cmd(["schtasks", "/Change", "/TN", task_path, "/Disable"])
    if code == 0:
        _log(log, f"已禁用任务 {task_path}")
        return ActionResult(True, f"禁用任务 {task_path}")
    # 任务可能不存在
    msg = (err or out or "").strip()
    if "找不到" in msg or "cannot find" in msg.lower() or "ERROR: The system cannot find" in msg:
        return ActionResult(True, f"任务不存在(跳过) {task_path}")
    return ActionResult(False, f"禁用任务失败 {task_path}: {msg[:120]}")


def enable_task(task_path: str, log: LogFn = None) -> ActionResult:
    code, out, err = run_cmd(["schtasks", "/Change", "/TN", task_path, "/Enable"])
    if code == 0:
        _log(log, f"已启用任务 {task_path}")
        return ActionResult(True, f"启用任务 {task_path}")
    msg = (err or out or "").strip()
    if "找不到" in msg or "cannot find" in msg.lower():
        return ActionResult(True, f"任务不存在(跳过) {task_path}")
    return ActionResult(False, f"启用任务失败 {task_path}: {msg[:120]}")


def apply_tasks(log: LogFn = None) -> List[ActionResult]:
    return [disable_task(t, log) for t in TARGET_TASKS]


def restore_tasks(log: LogFn = None) -> List[ActionResult]:
    return [enable_task(t, log) for t in TARGET_TASKS]


# ---------------------------------------------------------------------------
# 实时守护计划任务（本软件自身）
# ---------------------------------------------------------------------------

def get_exe_path() -> str:
    import sys
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(sys.argv[0])


def install_guard_task(log: LogFn = None) -> ActionResult:
    """每 15 分钟静默重新施加保护。"""
    exe = get_exe_path()
    # 用 schtasks 创建，启动时带 --guard 参数
    # 先删除旧任务
    run_cmd(["schtasks", "/Delete", "/TN", PROTECTION_TASK_NAME, "/F"])
    # 创建：每 15 分钟
    # /SC MINUTE /MO 15
    cmd = [
        "schtasks",
        "/Create",
        "/TN",
        PROTECTION_TASK_NAME,
        "/TR",
        f'"{exe}" --guard',
        "/SC",
        "MINUTE",
        "/MO",
        "15",
        "/RL",
        "HIGHEST",
        "/F",
    ]
    code, out, err = run_cmd(cmd)
    if code == 0:
        _log(log, "已安装实时守护计划任务（每15分钟）")
        return ActionResult(True, "实时守护任务已安装")
    # 备用：登录时运行
    cmd2 = [
        "schtasks",
        "/Create",
        "/TN",
        PROTECTION_TASK_NAME,
        "/TR",
        f'"{exe}" --guard',
        "/SC",
        "ONLOGON",
        "/RL",
        "HIGHEST",
        "/F",
    ]
    code2, out2, err2 = run_cmd(cmd2)
    if code2 == 0:
        _log(log, "已安装实时守护计划任务（登录时）")
        return ActionResult(True, "实时守护任务已安装(登录触发)")
    return ActionResult(False, f"安装守护任务失败: {(err or out or err2 or out2)[:200]}")


def remove_guard_task(log: LogFn = None) -> ActionResult:
    code, out, err = run_cmd(["schtasks", "/Delete", "/TN", PROTECTION_TASK_NAME, "/F"])
    if code == 0:
        _log(log, "已移除实时守护计划任务")
        return ActionResult(True, "实时守护任务已移除")
    return ActionResult(True, "守护任务不存在或已移除")


def guard_task_exists() -> bool:
    code, out, _ = run_cmd(["schtasks", "/Query", "/TN", PROTECTION_TASK_NAME])
    return code == 0


# ---------------------------------------------------------------------------
# 组合操作
# ---------------------------------------------------------------------------

def enable_protection(log: LogFn = None, with_guard: bool = True) -> List[ActionResult]:
    results: List[ActionResult] = []
    if not is_admin():
        return [ActionResult(False, "需要管理员权限")]
    _log(log, "===== 启用全面更新防护 =====")
    results.extend(apply_policies(log))
    results.extend(apply_services(log))
    results.extend(apply_tasks(log))
    if with_guard:
        results.append(install_guard_task(log))
    # 刷新策略
    run_cmd(["gpupdate", "/target:computer", "/force"], timeout=60)
    _log(log, "===== 防护已启用 =====")
    return results


def disable_protection(log: LogFn = None) -> List[ActionResult]:
    results: List[ActionResult] = []
    if not is_admin():
        return [ActionResult(False, "需要管理员权限")]
    _log(log, "===== 关闭更新防护（恢复系统默认） =====")
    results.append(remove_guard_task(log))
    results.extend(remove_policies(log))
    results.extend(restore_services(log))
    results.extend(restore_tasks(log))
    run_cmd(["gpupdate", "/target:computer", "/force"], timeout=60)
    _log(log, "===== 防护已关闭 =====")
    return results


def silent_reapply() -> None:
    """守护模式：无 UI 重新施加关键策略与服务禁用。"""
    if not is_admin():
        return
    if not is_protection_flag_on():
        return
    apply_policies()
    apply_services()
    apply_tasks()


def collect_status() -> SystemStatus:
    st = SystemStatus()
    st.is_admin = is_admin()
    st.protection_enabled = is_protection_flag_on() and is_policy_active()
    st.policy_active = is_policy_active()
    st.guard_task_exists = guard_task_exists()
    details = []
    blocked = 0
    total = len(TARGET_SERVICES)
    for name, display in TARGET_SERVICES:
        state = get_service_state(name)
        st.service_states[name] = state
        mark = "✓" if state in ("DISABLED", "STOPPED") else "!"
        if state in ("DISABLED", "STOPPED", "NOT_FOUND"):
            blocked += 1
        details.append(f"{mark} {display} ({name}): {state}")
    details.append(f"组策略 NoAutoUpdate: {'已生效' if st.policy_active else '未生效'}")
    details.append(f"实时守护任务: {'已安装' if st.guard_task_exists else '未安装'}")
    details.append(f"保护标记: {'开启' if is_protection_flag_on() else '关闭'}")
    st.details = details
    if st.protection_enabled and blocked >= total - 1:
        st.summary = "防护运行中 — 系统更新与提醒已被拦截"
    elif st.protection_enabled:
        st.summary = "防护部分生效 — 建议重新启用以加固"
    elif st.policy_active:
        st.summary = "检测到策略残留 — 可开启完整防护或完全恢复"
    else:
        st.summary = "防护未开启 — Windows 可正常检查并安装更新"
    return st
