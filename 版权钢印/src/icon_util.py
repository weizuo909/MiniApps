# -*- coding: utf-8 -*-
"""把 .ico 写入 exe 的图标资源，并刷新资源管理器图标缓存。"""

from __future__ import annotations

import ctypes
import struct
import sys
from ctypes import wintypes
from pathlib import Path
from typing import Optional


kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32
user32 = ctypes.windll.user32

kernel32.GetLastError.restype = wintypes.DWORD
kernel32.SetLastError.argtypes = [wintypes.DWORD]


def MAKEINTRESOURCE(i: int):
    """等价于 Windows MAKEINTRESOURCE 宏。"""
    return ctypes.cast(ctypes.c_void_p(int(i) & 0xFFFF), wintypes.LPCWSTR)


def find_companion_icon(exe_path: Path) -> Optional[Path]:
    """查找与程序配套的图标文件。"""
    folder = Path(exe_path).parent
    stem = Path(exe_path).stem
    if stem.endswith(".zhcore"):
        stem = stem[: -len(".zhcore")]
    candidates = [
        folder / f"{stem}.ico",
        folder / "logo.ico",
        folder / "icon.ico",
        folder / "assets" / "logo.ico",
        folder / "src" / "assets" / "logo.ico",
    ]
    for p in candidates:
        if p.is_file() and p.stat().st_size > 0:
            return p
    icos = [p for p in folder.glob("*.ico") if p.is_file() and p.stat().st_size > 0]
    if len(icos) == 1:
        return icos[0]
    # 多个时优先与 stem 同名包含关系
    for p in icos:
        if stem in p.stem or p.stem in stem:
            return p
    return icos[0] if icos else None


def apply_icon_to_exe(exe_path: Path, ico_path: Optional[Path] = None) -> bool:
    """将 ico 写入 exe。成功返回 True。"""
    exe_path = Path(exe_path)
    if not exe_path.is_file():
        return False
    if ico_path is None:
        ico_path = find_companion_icon(exe_path)
    if not ico_path or not Path(ico_path).is_file():
        return False
    ico_path = Path(ico_path)
    try:
        ok = _update_exe_icon_win32(exe_path, ico_path)
        if ok:
            refresh_shell_icon(exe_path)
        return ok
    except Exception as e:
        print(f"apply_icon error: {e}", file=sys.stderr)
        return False


def _parse_ico(data: bytes):
    """解析 ICO，返回 [(width, height, bpp, image_bytes), ...]"""
    if len(data) < 6:
        raise ValueError("ico too small")
    reserved, itype, count = struct.unpack_from("<HHH", data, 0)
    if itype != 1 or count < 1:
        raise ValueError("not an icon")
    entries = []
    offset = 6
    for _ in range(count):
        w, h, ncolors, reserved_b, planes, bitcount, bytes_in_res, img_offset = struct.unpack_from(
            "<BBBBHHII", data, offset
        )
        offset += 16
        width = w or 256
        height = h or 256
        if img_offset + bytes_in_res > len(data):
            continue
        chunk = data[img_offset : img_offset + bytes_in_res]
        # PNG 图标 bitcount 可能为 0
        bpp = bitcount or (32 if chunk[:8] == b"\x89PNG\r\n\x1a\n" else 32)
        entries.append((width, height, bpp, chunk))
    if not entries:
        raise ValueError("no icon images")
    # 保持 ICO 原有顺序更稳妥，但大图优先有时更好；按面积升序写入（小到大）
    entries.sort(key=lambda e: (e[0] * e[1], e[2]))
    return entries


def _update_exe_icon_win32(exe_path: Path, ico_path: Path) -> bool:
    data = ico_path.read_bytes()
    icons = _parse_ico(data)

    RT_ICON = 3
    RT_GROUP_ICON = 14
    # 使用中性语言；部分程序用 0x0409，两端都试
    LANGS = (0, 0x0409)

    BeginUpdateResourceW = kernel32.BeginUpdateResourceW
    BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    BeginUpdateResourceW.restype = wintypes.HANDLE

    UpdateResourceW = kernel32.UpdateResourceW
    UpdateResourceW.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.WORD,
        wintypes.LPVOID,
        wintypes.DWORD,
    ]
    UpdateResourceW.restype = wintypes.BOOL

    EndUpdateResourceW = kernel32.EndUpdateResourceW
    EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
    EndUpdateResourceW.restype = wintypes.BOOL

    # bDeleteExistingResources=False：保留其它资源
    h = BeginUpdateResourceW(str(exe_path), False)
    if not h:
        err = kernel32.GetLastError()
        raise RuntimeError(f"BeginUpdateResource failed, err={err}")

    try:
        # 删除常见 ID 的旧图标
        for lang in LANGS:
            for i in range(1, 64):
                UpdateResourceW(h, MAKEINTRESOURCE(RT_ICON), MAKEINTRESOURCE(i), lang, None, 0)
            for name_id in (1, 2, 3, 100, 101, 128, 256):
                UpdateResourceW(
                    h, MAKEINTRESOURCE(RT_GROUP_ICON), MAKEINTRESOURCE(name_id), lang, None, 0
                )

        group_entries = []
        for idx, (width, height, bpp, chunk) in enumerate(icons, start=1):
            buf = (ctypes.c_char * len(chunk)).from_buffer_copy(chunk)
            ok = UpdateResourceW(
                h,
                MAKEINTRESOURCE(RT_ICON),
                MAKEINTRESOURCE(idx),
                0,
                ctypes.byref(buf),
                len(chunk),
            )
            if not ok:
                err = kernel32.GetLastError()
                EndUpdateResourceW(h, True)
                raise RuntimeError(f"UpdateResource RT_ICON#{idx} failed, err={err}")

            planes = 1
            bitcount = bpp if bpp else 32
            w_b = 0 if width >= 256 else width
            h_b = 0 if height >= 256 else height
            group_entries.append(
                struct.pack(
                    "<BBBBHHIH",
                    w_b,
                    h_b,
                    0,
                    0,
                    planes,
                    bitcount,
                    len(chunk),
                    idx,
                )
            )

        group = struct.pack("<HHH", 0, 1, len(group_entries)) + b"".join(group_entries)
        gbuf = (ctypes.c_char * len(group)).from_buffer_copy(group)
        ok = UpdateResourceW(
            h,
            MAKEINTRESOURCE(RT_GROUP_ICON),
            MAKEINTRESOURCE(1),
            0,
            ctypes.byref(gbuf),
            len(group),
        )
        if not ok:
            err = kernel32.GetLastError()
            EndUpdateResourceW(h, True)
            raise RuntimeError(f"UpdateResource GROUP_ICON failed, err={err}")

        if not EndUpdateResourceW(h, False):
            err = kernel32.GetLastError()
            raise RuntimeError(f"EndUpdateResource failed, err={err}")
        return True
    except Exception:
        try:
            EndUpdateResourceW(h, True)
        except Exception:
            pass
        raise


def refresh_shell_icon(path: Optional[Path] = None) -> None:
    """通知 Shell 刷新图标。"""
    SHCNE_ASSOCCHANGED = 0x08000000
    SHCNE_UPDATEITEM = 0x00002000
    SHCNF_IDLIST = 0x0000
    SHCNF_PATHW = 0x0005
    SHCNF_FLUSH = 0x1000
    try:
        if path is not None:
            shell32.SHChangeNotify(
                SHCNE_UPDATEITEM,
                SHCNF_PATHW | SHCNF_FLUSH,
                str(path),
                None,
            )
        shell32.SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST | SHCNF_FLUSH, None, None)
    except Exception:
        pass


def rebuild_icon_cache() -> None:
    """
    尝试清理并重建系统图标缓存（需重启 explorer）。
    比单文件刷新更彻底。
    """
    import os
    import subprocess
    from pathlib import Path as P

    local = P(os.environ.get("LOCALAPPDATA", ""))
    # Win10/11 icon cache 数据库
    candidates = [
        local / "IconCache.db",
        local / "Microsoft" / "Windows" / "Explorer",
    ]
    try:
        # 删 Explorer 下的 iconcache_*.db
        exp = local / "Microsoft" / "Windows" / "Explorer"
        if exp.is_dir():
            for f in exp.glob("iconcache*.db"):
                try:
                    f.unlink()
                except Exception:
                    pass
            for f in exp.glob("thumbcache_*.db"):
                # 不删缩略图大库，仅 iconcache
                pass
        ic = local / "IconCache.db"
        if ic.is_file():
            try:
                ic.unlink()
            except Exception:
                pass
    except Exception:
        pass

    # 重启 explorer 使缓存重建
    try:
        subprocess.run(["taskkill", "/f", "/im", "explorer.exe"], capture_output=True)
        subprocess.Popen(["explorer.exe"])
    except Exception:
        pass
    refresh_shell_icon(None)


def restore_icons_for_exes(exe_paths: list[Path], rebuild_cache: bool = False) -> list[tuple[str, bool, str]]:
    """批量为 exe 写回伴生图标。"""
    results = []
    for exe in exe_paths:
        exe = Path(exe)
        ico = find_companion_icon(exe)
        if not exe.is_file():
            results.append((str(exe), False, "exe 不存在"))
            continue
        if not ico:
            results.append((str(exe), False, "找不到 .ico"))
            continue
        try:
            ok = apply_icon_to_exe(exe, ico)
            results.append((str(exe), ok, f"ico={ico.name}" if ok else "写入失败"))
        except Exception as e:
            results.append((str(exe), False, str(e)))
    if rebuild_cache:
        rebuild_icon_cache()
    else:
        refresh_shell_icon(None)
    return results


if __name__ == "__main__":
    # 命令行：python icon_util.py exe1.exe exe2.exe ...
    paths = [Path(a) for a in sys.argv[1:]]
    if not paths:
        print("usage: icon_util.py <exe> [exe...]")
        raise SystemExit(2)
    for name, ok, msg in restore_icons_for_exes(paths, rebuild_cache=False):
        print(("OK" if ok else "FAIL"), name, msg)
