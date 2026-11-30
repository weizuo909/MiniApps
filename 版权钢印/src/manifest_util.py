# -*- coding: utf-8 -*-
"""
读取 / 写入 PE 嵌入的 application manifest（UAC 执行级别）。

需要管理员权限的程序（requireAdministrator）若被 asInvoker 小壳
用 CreateProcess 拉起，会报「请求的操作需要提升」。
钢印时应把入口壳与水印运行时的执行级别对齐到原程序。
"""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes
from pathlib import Path
from typing import Optional

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LOAD_LIBRARY_AS_DATAFILE = 0x00000002
RT_MANIFEST = 24
CREATEPROCESS_MANIFEST_RESOURCE_ID = 1
LANG_NEUTRAL = 0

kernel32.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
kernel32.LoadLibraryExW.restype = wintypes.HMODULE
kernel32.FreeLibrary.argtypes = [wintypes.HMODULE]
kernel32.FreeLibrary.restype = wintypes.BOOL
kernel32.FindResourceW.argtypes = [wintypes.HMODULE, wintypes.LPCWSTR, wintypes.LPCWSTR]
kernel32.FindResourceW.restype = wintypes.HRSRC
kernel32.LoadResource.argtypes = [wintypes.HMODULE, wintypes.HRSRC]
kernel32.LoadResource.restype = wintypes.HGLOBAL
kernel32.LockResource.argtypes = [wintypes.HGLOBAL]
kernel32.LockResource.restype = ctypes.c_void_p
kernel32.SizeofResource.argtypes = [wintypes.HMODULE, wintypes.HRSRC]
kernel32.SizeofResource.restype = wintypes.DWORD
kernel32.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
kernel32.BeginUpdateResourceW.restype = wintypes.HANDLE
kernel32.UpdateResourceW.argtypes = [
    wintypes.HANDLE,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.WORD,
    ctypes.c_void_p,
    wintypes.DWORD,
]
kernel32.UpdateResourceW.restype = wintypes.BOOL
kernel32.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
kernel32.EndUpdateResourceW.restype = wintypes.BOOL


def _makeintresource(i: int):
    return ctypes.cast(ctypes.c_void_p(int(i) & 0xFFFF), wintypes.LPCWSTR)


LEVELS = ("asInvoker", "highestAvailable", "requireAdministrator")


def read_manifest_xml(exe_path: Path) -> Optional[str]:
    """读取 exe 内嵌 manifest XML；失败返回 None。"""
    exe_path = Path(exe_path)
    if not exe_path.is_file():
        return None
    hmod = kernel32.LoadLibraryExW(str(exe_path), None, LOAD_LIBRARY_AS_DATAFILE)
    if not hmod:
        return None
    try:
        for rid in (1, 2, 3):
            hrsrc = kernel32.FindResourceW(hmod, _makeintresource(rid), _makeintresource(RT_MANIFEST))
            if not hrsrc:
                continue
            size = int(kernel32.SizeofResource(hmod, hrsrc) or 0)
            if size <= 0:
                continue
            hglob = kernel32.LoadResource(hmod, hrsrc)
            if not hglob:
                continue
            ptr = kernel32.LockResource(hglob)
            if not ptr:
                continue
            raw = ctypes.string_at(ptr, size)
            # 去掉尾部 NUL
            raw = raw.rstrip(b"\x00")
            for enc in ("utf-8", "utf-16-le", "utf-16"):
                try:
                    text = raw.decode(enc)
                    if "assembly" in text.lower() or "requestedExecutionLevel" in text:
                        return text
                except Exception:
                    continue
            return raw.decode("utf-8", errors="replace")
    finally:
        kernel32.FreeLibrary(hmod)
    return None


def get_execution_level(exe_path: Path) -> str:
    """返回 asInvoker / highestAvailable / requireAdministrator（默认 asInvoker）。"""
    xml = read_manifest_xml(exe_path)
    if not xml:
        return "asInvoker"
    m = re.search(
        r'requestedExecutionLevel[^>]*\blevel\s*=\s*["\'](asInvoker|highestAvailable|requireAdministrator)["\']',
        xml,
        flags=re.I,
    )
    if m:
        return m.group(1)
    return "asInvoker"


def needs_elevation(exe_path: Path) -> bool:
    return get_execution_level(exe_path) == "requireAdministrator"


def _default_manifest(level: str) -> str:
    if level not in LEVELS:
        level = "asInvoker"
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity version="1.0.0.0" name="ZhStamp.Entry" type="win32"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="{level}" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{{e2011457-1546-43c5-a5fe-008deee3d3f0}}"/>
      <supportedOS Id="{{35138b9a-5d96-4fbd-8e2d-a2440225f93a}}"/>
      <supportedOS Id="{{4a2f28e3-53b9-4441-ba9c-d69d4a4a6e38}}"/>
      <supportedOS Id="{{1f676c76-80e1-4239-95bb-83d0f6d0da78}}"/>
      <supportedOS Id="{{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}}"/>
    </application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2, PerMonitor</dpiAwareness>
    </windowsSettings>
  </application>
</assembly>
"""


def _patch_level_in_xml(xml: str, level: str) -> str:
    if level not in LEVELS:
        level = "asInvoker"
    new_xml, n = re.subn(
        r'(requestedExecutionLevel[^>]*\blevel\s*=\s*["\'])(asInvoker|highestAvailable|requireAdministrator)(["\'])',
        rf"\1{level}\3",
        xml,
        count=1,
        flags=re.I,
    )
    if n:
        return new_xml
    # 无 level 节点：在 </assembly> 前插入 trustInfo
    block = f"""  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="{level}" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
"""
    if re.search(r"</assembly>", xml, flags=re.I):
        return re.sub(r"</assembly>", block + "</assembly>", xml, count=1, flags=re.I)
    return _default_manifest(level)


def write_manifest_xml(exe_path: Path, xml: str) -> bool:
    """把 manifest 写入 exe 的 RT_MANIFEST / #1。"""
    exe_path = Path(exe_path)
    if not exe_path.is_file():
        return False
    data = xml.encode("utf-8")
    # 资源数据建议以 NUL 结尾
    buf = ctypes.create_string_buffer(data + b"\x00")
    h = kernel32.BeginUpdateResourceW(str(exe_path), False)
    if not h:
        return False
    try:
        ok = kernel32.UpdateResourceW(
            h,
            _makeintresource(RT_MANIFEST),
            _makeintresource(CREATEPROCESS_MANIFEST_RESOURCE_ID),
            LANG_NEUTRAL,
            ctypes.cast(buf, ctypes.c_void_p),
            len(data) + 1,
        )
        if not ok:
            kernel32.EndUpdateResourceW(h, True)  # discard
            return False
        return bool(kernel32.EndUpdateResourceW(h, False))
    except Exception:
        try:
            kernel32.EndUpdateResourceW(h, True)
        except Exception:
            pass
        return False


def set_execution_level(exe_path: Path, level: str) -> bool:
    """
    【已停用】历史上用 UpdateResource 改写 manifest 会导致
    「应用程序的并行配置不正确」(SxS)。需要提权请走小壳 runas 逻辑。
    保留函数签名以免旧调用崩溃，始终返回 False。
    """
    return False


def align_elevation_with_core(entry_exe: Path, core_exe: Path, *extra_exes: Path) -> str:
    """
    【已停用】不再改写 PE manifest。
    若 core 需要管理员，返回提示文案；实际提权由 ZhStampStub 运行时处理。
    """
    level = get_execution_level(core_exe)
    if level == "requireAdministrator":
        return "需管理员(运行时UAC)"
    if level == "highestAvailable":
        return "highestAvailable"
    return ""
