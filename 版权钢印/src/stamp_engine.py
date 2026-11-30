# -*- coding: utf-8 -*-
"""
钢印引擎：扫描 MiniApps 目录、包装 exe、还原、可选源码注入。
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional


STAMP_MARKER = ".zhstamp.json"
CORE_SUFFIX = ".zhcore.exe"
DEFAULT_TEXT = "版权所有 © weizuo909"
DEFAULT_OPACITY = 0.16  # 仔细看可见（过低会完全看不见）
DEFAULT_ANGLE = -30.0
DEFAULT_FONT_SIZE = 28
DEFAULT_FONT_FAMILY = "微软雅黑"
DEFAULT_DENSITY = "sparse"  # sparse | medium | dense

# 固定方向预设（标签, 角度°）。
# PIL.Image.rotate：正值=逆时针，负值=顺时针；0=真正水平横排。
# 负角 → 文字左高右低（\）；正角 → 左低右高（/）。
ANGLE_PRESETS: list[tuple[str, float]] = [
    ("水平", 0.0),
    ("微斜", -15.0),
    ("标准", -30.0),
    ("陡斜", -45.0),
    ("右斜", 30.0),
]

# 水印密度（标签, 内部键）。稠密类似弹幕式交错铺满。
DENSITY_PRESETS: list[tuple[str, str]] = [
    ("稀疏", "sparse"),
    ("适中", "medium"),
    ("稠密", "dense"),
]


def angle_preset_label(angle: float) -> str:
    """把角度映射到最近的预设标签。"""
    try:
        a = float(angle)
    except (TypeError, ValueError):
        return "标准"
    best = min(ANGLE_PRESETS, key=lambda p: abs(p[1] - a))
    return best[0]


def angle_from_preset(label: str) -> float:
    for name, deg in ANGLE_PRESETS:
        if name == label:
            return float(deg)
    return float(DEFAULT_ANGLE)


def normalize_density(value: object) -> str:
    """统一密度键：sparse / medium / dense。"""
    if value is None:
        return DEFAULT_DENSITY
    s = str(value).strip().lower()
    aliases = {
        "sparse": "sparse",
        "low": "sparse",
        "稀": "sparse",
        "稀疏": "sparse",
        "medium": "medium",
        "mid": "medium",
        "normal": "medium",
        "适中": "medium",
        "中等": "medium",
        "标准": "medium",
        "dense": "dense",
        "high": "dense",
        "稠密": "dense",
        "密集": "dense",
        "密": "dense",
    }
    if s in aliases:
        return aliases[s]
    # 中文标签直接匹配
    raw = str(value).strip()
    for label, key in DENSITY_PRESETS:
        if raw == label or s == label:
            return key
    return DEFAULT_DENSITY


def density_preset_label(density: object) -> str:
    key = normalize_density(density)
    for label, k in DENSITY_PRESETS:
        if k == key:
            return label
    return "稀疏"


def density_from_preset(label: str) -> str:
    raw = (label or "").strip()
    for name, key in DENSITY_PRESETS:
        if name == raw:
            return key
    return normalize_density(raw)

SKIP_DIR_NAMES = {
    "_internal",
    "src",
    "build",
    "dist",
    "__pycache__",
    "node_modules",
    ".git",
    "._stamp_payload",
    "assets",
}

SELF_NAMES = {
    "版权钢印",
    "版权钢印.exe",
    "zh_stamp",
    "ZhStamp",
}


@dataclass
class StampConfig:
    core: str
    text: str = DEFAULT_TEXT
    opacity: float = DEFAULT_OPACITY
    angle: float = DEFAULT_ANGLE
    font_size: int = DEFAULT_FONT_SIZE
    font_family: str = DEFAULT_FONT_FAMILY
    density: str = DEFAULT_DENSITY
    version: int = 1
    stamped_by: str = "版权钢印"

    def to_json(self) -> dict:
        d = asdict(self)
        d["density"] = normalize_density(d.get("density"))
        return d

    @classmethod
    def from_json(cls, data: dict) -> "StampConfig":
        return cls(
            core=str(data.get("core", "")),
            text=str(data.get("text") or DEFAULT_TEXT),
            opacity=float(data.get("opacity", DEFAULT_OPACITY)),
            angle=float(data.get("angle", DEFAULT_ANGLE)),
            font_size=int(data.get("font_size", DEFAULT_FONT_SIZE)),
            font_family=str(data.get("font_family") or DEFAULT_FONT_FAMILY),
            density=normalize_density(data.get("density", DEFAULT_DENSITY)),
            version=int(data.get("version", 1)),
            stamped_by=str(data.get("stamped_by", "版权钢印")),
        )


@dataclass
class AppTarget:
    name: str
    folder: Path
    exe_path: Path
    stamped: bool = False
    config_path: Optional[Path] = None
    core_path: Optional[Path] = None
    has_source: bool = False
    source_main: Optional[Path] = None

    @property
    def status(self) -> str:
        return "已钢印" if self.stamped else "未钢印"


@dataclass
class StampResult:
    target: AppTarget
    ok: bool
    message: str


def is_self_tool(path: Path) -> bool:
    stem = path.stem
    name = path.name
    if stem in SELF_NAMES or name in SELF_NAMES:
        return True
    if "版权钢印" in stem or stem.lower() == "zhstamp":
        return True
    return False


def config_path_for(exe: Path) -> Path:
    return exe.parent / f"{exe.stem}{STAMP_MARKER}"


def core_path_for(exe: Path) -> Path:
    return exe.parent / f"{exe.stem}{CORE_SUFFIX}"


def find_config_for_exe(exe: Path) -> Optional[Path]:
    cfg = config_path_for(exe)
    if cfg.is_file():
        return cfg
    matches = list(exe.parent.glob(f"*{STAMP_MARKER}"))
    if len(matches) == 1:
        return matches[0]
    return None


def load_config(path: Path) -> StampConfig:
    data = json.loads(path.read_text(encoding="utf-8"))
    return StampConfig.from_json(data)


def save_config(path: Path, cfg: StampConfig) -> None:
    path.write_text(
        json.dumps(cfg.to_json(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def pick_main_exe(folder: Path) -> Optional[Path]:
    """在工具文件夹根目录挑选主 exe。"""
    root_exes = [
        p
        for p in folder.iterdir()
        if p.is_file()
        and p.suffix.lower() == ".exe"
        and not p.name.lower().endswith(".zhcore.exe")
        and not p.name.startswith(".")
    ]
    if not root_exes:
        return None

    for p in root_exes:
        if p.stem == folder.name:
            return p

    reject_kw = ("uninstall", "setup", "update", "install")
    filtered = [p for p in root_exes if not any(k in p.stem.lower() for k in reject_kw)]
    candidates = filtered or root_exes

    for p in candidates:
        if find_config_for_exe(p):
            return p

    if len(candidates) == 1:
        return candidates[0]

    candidates.sort(key=lambda p: (0 if p.stem == folder.name else 1, -p.stat().st_size))
    return candidates[0]


def find_source_main(folder: Path) -> Optional[Path]:
    for rel in ("src/main.py", "main.py"):
        p = folder / rel
        if p.is_file():
            return p
    return None


def scan_apps(root: Path) -> list[AppTarget]:
    """扫描 MiniApps 根目录下的各程序。"""
    root = root.resolve()
    targets: list[AppTarget] = []

    if not root.is_dir():
        return targets

    for child in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not child.is_dir():
            continue
        if child.name in SKIP_DIR_NAMES or child.name.startswith("."):
            continue
        if is_self_tool(child):
            continue

        exe = pick_main_exe(child)
        if not exe or is_self_tool(exe):
            continue

        cfg_path = find_config_for_exe(exe)
        stamped = cfg_path is not None and core_path_for(exe).is_file()
        # 有配置或有 core 都算钢印态
        if cfg_path is not None or core_path_for(exe).is_file():
            stamped = True

        core_path = None
        if stamped:
            if cfg_path and cfg_path.is_file():
                try:
                    cfg = load_config(cfg_path)
                    core_path = (child / cfg.core) if cfg.core else core_path_for(exe)
                except Exception:
                    core_path = core_path_for(exe)
            else:
                core_path = core_path_for(exe)

        src_main = find_source_main(child)
        targets.append(
            AppTarget(
                name=child.name,
                folder=child,
                exe_path=exe,
                stamped=stamped,
                config_path=cfg_path,
                core_path=core_path,
                has_source=src_main is not None,
                source_main=src_main,
            )
        )

    for exe in sorted(root.glob("*.exe"), key=lambda p: p.name.lower()):
        if is_self_tool(exe) or exe.name.lower().endswith(".zhcore.exe"):
            continue
        if any(t.exe_path.resolve() == exe.resolve() for t in targets):
            continue
        cfg_path = find_config_for_exe(exe)
        stamped = cfg_path is not None or core_path_for(exe).is_file()
        core_path = None
        if stamped and cfg_path and cfg_path.is_file():
            try:
                cfg = load_config(cfg_path)
                core_path = exe.parent / cfg.core
            except Exception:
                core_path = core_path_for(exe)
        targets.append(
            AppTarget(
                name=exe.stem,
                folder=exe.parent,
                exe_path=exe,
                stamped=stamped,
                config_path=cfg_path,
                core_path=core_path,
                has_source=False,
                source_main=None,
            )
        )

    return targets


def _frozen_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _search_dirs() -> list[Path]:
    dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent)
    here = Path(__file__).resolve().parent
    dirs.extend([here, here.parent, here / "dist", here / "tools", here.parent / "tools"])
    # 去重
    out: list[Path] = []
    seen = set()
    for d in dirs:
        try:
            r = d.resolve()
        except Exception:
            r = d
        if r not in seen:
            seen.add(r)
            out.append(r)
    return out


def find_portable_launcher() -> Optional[Path]:
    """水印运行时 zhstamp_rt.exe（可被小壳拉起做 --overlay）。"""
    names = ("zhstamp_rt.exe", "ZhStampRT.exe", "钢印启动器.exe")
    for d in _search_dirs():
        for name in names:
            p = d / name
            if p.is_file():
                return p.resolve()
    return None


def find_entry_stub() -> Optional[Path]:
    """
    极小入口壳 ZhStampStub.exe（~6KB，可安全写图标）。
    由 C# 编译，负责启动 .zhcore 并拉起 zhstamp_rt --overlay。
    """
    names = ("ZhStampStub.exe", "zhstamp_stub.exe", "钢印入口壳.exe")
    for d in _search_dirs():
        for name in names:
            p = d / name
            if p.is_file() and p.stat().st_size < 2_000_000:
                return p.resolve()
    return None


def can_stamp_now() -> tuple[bool, str]:
    if find_portable_launcher() is None and not getattr(sys, "frozen", False):
        return (
            False,
            "找不到 zhstamp_rt.exe。请先打包生成「版权钢印.exe」与「zhstamp_rt.exe」。",
        )
    # 小壳优先；没有小壳时退回旧方案（整包当入口，图标可能不对）
    return True, ""


def _launcher_source_path() -> Path:
    """旧方案：整包启动器。"""
    portable = find_portable_launcher()
    if portable is not None:
        return portable
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve()
    raise FileNotFoundError("未找到 zhstamp_rt.exe 启动器")


def _entry_and_runtime() -> tuple[Path, Path]:
    """
    返回 (入口文件源, 水印运行时源)。
    优先：小壳 + zhstamp_rt；否则入口=运行时（旧兼容）。
    """
    rt = find_portable_launcher()
    stub = find_entry_stub()
    if rt is None and getattr(sys, "frozen", False):
        rt = Path(sys.executable).resolve()
    if rt is None:
        raise FileNotFoundError("未找到 zhstamp_rt.exe")
    if stub is not None:
        return stub, rt
    return rt, rt


def _find_rcedit() -> Optional[Path]:
    """查找 rcedit-x64.exe（写图标用，兼容 PyInstaller onefile）。"""
    names = ("rcedit-x64.exe", "rcedit.exe")
    candidates: list[Path] = []
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent)
        # 管理工具旁 tools/
        candidates.append(Path(sys.executable).resolve().parent / "tools")
        candidates.append(Path(sys.executable).resolve().parent / "src" / "tools")
    here = Path(__file__).resolve().parent
    candidates.extend([here / "tools", here, here.parent / "tools", here.parent])
    for d in candidates:
        for n in names:
            p = d / n
            if p.is_file():
                return p
    return None


def _restore_original_icon_silent(exe: Path, icon_hint: Optional[Path] = None) -> None:
    """
    把原程序伴生 .ico 写回入口 exe 外观。
    优先 rcedit（对 PyInstaller onefile 比 UpdateResource 稳），失败再尝试 icon_util。
    """
    try:
        from icon_util import apply_icon_to_exe, find_companion_icon, refresh_shell_icon

        ico = icon_hint or find_companion_icon(exe)
        if not ico or not Path(ico).is_file():
            return
        ico = Path(ico)
        rcedit = _find_rcedit()
        if rcedit is not None:
            import subprocess

            r = subprocess.run(
                [str(rcedit), str(exe), "--set-icon", str(ico)],
                capture_output=True,
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode == 0:
                try:
                    refresh_shell_icon(exe)
                except Exception:
                    pass
                return
        # 回退：可能对 onefile 失败，忽略错误
        apply_icon_to_exe(exe, ico)
    except Exception:
        pass


def _install_stamp_files(exe: Path, core_path: Path, icon_hint: Optional[Path]) -> str:
    """
    写入入口壳 + 旁路运行时 + 配置用 core 名已就绪。
    返回说明片段。
    """
    entry_src, rt_src = _entry_and_runtime()
    # 入口：小壳（优先）
    shutil.copy2(entry_src, exe)
    note = "小壳入口"
    # 旁路运行时：始终放一份，避免依赖目录结构
    side_rt = exe.parent / f"{exe.stem}.zhstamp_rt.exe"
    side_rt_installed: Optional[Path] = None
    if entry_src.resolve() != rt_src.resolve():
        shutil.copy2(rt_src, side_rt)
        note += "+独立水印进程"
        side_rt_installed = side_rt
    else:
        # 旧方案：入口即运行时，无需 side
        if side_rt.is_file() and side_rt.resolve() != exe.resolve():
            try:
                side_rt.unlink()
            except Exception:
                pass
        note = "整包启动器"

    _restore_original_icon_silent(exe, icon_hint)

    # 注意：不要用 UpdateResource 改写入口/运行时的 manifest。
    # 改坏会导致「并行配置不正确」(SxS)。需要管理员的程序由小壳运行时
    # 捕获 ERROR_ELEVATION_REQUIRED(740) 后 ShellExecute+runas 提权启动。
    try:
        from manifest_util import needs_elevation

        if needs_elevation(core_path):
            note += "+需管理员(运行时UAC)"
    except Exception:
        pass

    return note


def stamp_one(
    target: AppTarget,
    *,
    text: str = DEFAULT_TEXT,
    opacity: float = DEFAULT_OPACITY,
    angle: float = DEFAULT_ANGLE,
    font_size: int = DEFAULT_FONT_SIZE,
    font_family: str = DEFAULT_FONT_FAMILY,
    density: str = DEFAULT_DENSITY,
    force: bool = False,
) -> StampResult:
    """
    包装单个程序：
      原 exe → 同名.zhcore.exe
      入口 exe = 小壳 ZhStampStub（原图标）
      同名.zhstamp_rt.exe = 水印运行时
      同名.zhstamp.json = 配置
    打开时：小壳启动原程序 + 拉起水印，不挡点击。
    """
    ok, reason = can_stamp_now()
    if not ok:
        return StampResult(target, False, reason)

    exe = target.exe_path
    folder = exe.parent

    if not exe.is_file():
        return StampResult(target, False, f"找不到程序：{exe}")
    if is_self_tool(exe):
        return StampResult(target, False, "跳过自身工具")

    cfg_path = config_path_for(exe)
    core_path = core_path_for(exe)
    core_name = core_path.name

    icon_hint = None
    try:
        from icon_util import find_companion_icon

        icon_hint = find_companion_icon(exe)
    except Exception:
        pass

    dens = normalize_density(density)
    cfg_obj = StampConfig(
        core=core_name,
        text=text,
        opacity=opacity,
        angle=angle,
        font_size=font_size,
        font_family=font_family,
        density=dens,
    )

    try:
        # 情况 A：尚未钢印 —— 当前 exe 就是原程序
        if not core_path.is_file() and not cfg_path.is_file():
            exe.rename(core_path)
            note = _install_stamp_files(exe, core_path, icon_hint)
            save_config(cfg_path, cfg_obj)
            target.stamped = True
            target.config_path = cfg_path
            target.core_path = core_path
            return StampResult(target, True, f"钢印成功（{note}，浅水印不挡操作）")

        # 情况 B：已有 core —— 更新入口/运行时/配置
        if core_path.is_file():
            note = _install_stamp_files(exe, core_path, icon_hint)
            save_config(cfg_path, cfg_obj)
            target.stamped = True
            target.config_path = cfg_path
            target.core_path = core_path
            return StampResult(target, True, f"已更新（{note}）")

        # 情况 C：有配置无 core —— 残缺
        if force and exe.is_file() and not core_path.is_file():
            exe.rename(core_path)
            note = _install_stamp_files(exe, core_path, icon_hint)
            save_config(cfg_path, cfg_obj)
            return StampResult(target, True, f"强制修复并钢印成功（{note}）")

        return StampResult(target, False, "钢印状态异常：有配置但缺少 .zhcore.exe，可尝试还原后重做")
    except Exception as e:
        return StampResult(target, False, f"钢印失败：{e}")


def unstamp_one(target: AppTarget) -> StampResult:
    """还原：删除启动器，core 改回原名，删除配置。"""
    exe = target.exe_path
    folder = exe.parent
    cfg_path = find_config_for_exe(exe) or config_path_for(exe)

    core_path: Optional[Path] = None
    if cfg_path.is_file():
        try:
            cfg = load_config(cfg_path)
            core_path = folder / cfg.core
        except Exception as e:
            return StampResult(target, False, f"读取配置失败：{e}")

    if core_path is None or not core_path.is_file():
        # 兜底：目录内任意 *.zhcore.exe
        cores = list(folder.glob("*.zhcore.exe"))
        if len(cores) == 1:
            core_path = cores[0]
        elif (folder / f"{exe.stem}{CORE_SUFFIX}").is_file():
            core_path = folder / f"{exe.stem}{CORE_SUFFIX}"
        else:
            return StampResult(target, False, "未检测到原程序（.zhcore.exe），无法还原")

    try:
        # 若入口正在运行会失败 —— 给出明确提示
        if exe.is_file():
            try:
                exe.unlink()
            except PermissionError:
                return StampResult(
                    target,
                    False,
                    "无法删除启动器（程序可能正在运行）。请先关闭该程序再还原。",
                )
        # 目标名若被占用
        if exe.is_file():
            return StampResult(target, False, f"入口仍存在，无法还原：{exe.name}")
        core_path.rename(exe)
        if cfg_path.is_file():
            try:
                cfg_path.unlink()
            except Exception:
                pass
        # 清理 stamp 配置与旁路运行时
        for extra in folder.glob(f"*{STAMP_MARKER}"):
            try:
                extra.unlink()
            except Exception:
                pass
        for extra in folder.glob("*.zhstamp_rt.exe"):
            try:
                extra.unlink()
            except Exception:
                pass
        side = folder / f"{exe.stem}.zhstamp_rt.exe"
        if side.is_file():
            try:
                side.unlink()
            except Exception:
                pass
    except Exception as e:
        return StampResult(target, False, f"还原失败：{e}")

    target.stamped = False
    target.config_path = None
    target.core_path = None
    return StampResult(target, True, "已还原")


def stamp_all(
    root: Path,
    *,
    text: str = DEFAULT_TEXT,
    opacity: float = DEFAULT_OPACITY,
    angle: float = DEFAULT_ANGLE,
    font_size: int = DEFAULT_FONT_SIZE,
    font_family: str = DEFAULT_FONT_FAMILY,
    density: str = DEFAULT_DENSITY,
    only_unstamped: bool = False,
) -> list[StampResult]:
    results: list[StampResult] = []
    for t in scan_apps(root):
        if only_unstamped and t.stamped:
            results.append(StampResult(t, True, "已跳过（已钢印）"))
            continue
        results.append(
            stamp_one(
                t,
                text=text,
                opacity=opacity,
                angle=angle,
                font_size=font_size,
                font_family=font_family,
                density=density,
                force=False,
            )
        )
    return results


def unstamp_all(root: Path) -> list[StampResult]:
    results: list[StampResult] = []
    for t in scan_apps(root):
        if not t.stamped and not core_path_for(t.exe_path).is_file():
            results.append(StampResult(t, True, "未钢印，跳过"))
            continue
        results.append(unstamp_one(t))
    return results


# ---------------------------------------------------------------------------
# 源码注入
# ---------------------------------------------------------------------------

INJECT_MARKER = "# [ZH_STAMP_WATERMARK]"
PAGE_WATERMARK_FILENAME = "page_watermark.py"


def inject_source_watermark(target: AppTarget, text: str = DEFAULT_TEXT) -> StampResult:
    """把 page_watermark 模块拷入 src，并在 main.py 注入 attach 调用。"""
    if not target.source_main or not target.source_main.is_file():
        return StampResult(target, False, "无源码 main.py，跳过注入")

    src_dir = target.source_main.parent
    module_src = Path(__file__).resolve().parent / PAGE_WATERMARK_FILENAME
    if not module_src.is_file():
        return StampResult(target, False, f"缺少模块 {PAGE_WATERMARK_FILENAME}")

    try:
        shutil.copy2(module_src, src_dir / PAGE_WATERMARK_FILENAME)
        main_text = target.source_main.read_text(encoding="utf-8")
        if INJECT_MARKER in main_text:
            return StampResult(target, True, "源码已含钢印标记，已更新 page_watermark.py")

        inject_import = (
            f"\n{INJECT_MARKER}\n"
            f"try:\n"
            f"    from page_watermark import attach_page_watermark as _zh_attach_wm\n"
            f"except Exception:\n"
            f"    _zh_attach_wm = None\n"
        )

        lines = main_text.splitlines(keepends=True)
        insert_at = 0
        for i, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("import ") or stripped.startswith("from "):
                insert_at = i + 1
            elif stripped and not stripped.startswith("#") and insert_at > 0:
                if not stripped.startswith("from __future__"):
                    break
        lines.insert(insert_at, inject_import)
        new_text = "".join(lines)

        hook = (
            f"\n        {INJECT_MARKER}\n"
            f"        if _zh_attach_wm is not None:\n"
            f"            try:\n"
            f"                _zh_attach_wm(self, text={text!r})\n"
            f"            except Exception:\n"
            f"                pass\n"
        )
        needle = "super().__init__()"
        if needle in new_text and f"{INJECT_MARKER}\n        if _zh_attach_wm" not in new_text:
            idx = new_text.find(needle)
            end = idx + len(needle)
            nl = ""
            if end < len(new_text) and new_text[end] == "\n":
                nl = "\n"
                end += 1
            elif end + 1 < len(new_text) and new_text[end : end + 2] == "\r\n":
                nl = "\r\n"
                end += 2
            new_text = new_text[:idx] + needle + nl + hook + new_text[end:]
        else:
            return StampResult(
                target,
                False,
                "未找到 super().__init__()，请手动在主窗口初始化后调用 attach_page_watermark",
            )

        target.source_main.write_text(new_text, encoding="utf-8")
    except Exception as e:
        return StampResult(target, False, f"源码注入失败：{e}")

    return StampResult(target, True, "源码注入成功（需重新打包后 exe 才带进程内水印）")


def inject_all_sources(root: Path, text: str = DEFAULT_TEXT) -> list[StampResult]:
    results: list[StampResult] = []
    for t in scan_apps(root):
        if not t.has_source:
            results.append(StampResult(t, True, "无源码，跳过"))
            continue
        results.append(inject_source_watermark(t, text=text))
    return results
