# -*- coding: utf-8 -*-
"""
轻量钢印启动器入口。

模式：
1) 兼容旧：同目录有 .zhstamp.json 时，自己当入口启动 core + 水印
2) 新：--overlay --config x --wait-pid N  仅挂水印（由小壳 ZhStampStub 拉起）
"""

from __future__ import annotations

import sys


def _has_overlay_args(argv: list[str]) -> bool:
    return "--overlay" in argv or "--wait-pid" in argv


if __name__ == "__main__":
    if _has_overlay_args(sys.argv):
        from launcher import run_overlay_safe

        raise SystemExit(run_overlay_safe(sys.argv))
    from launcher import run_launcher_safe

    raise SystemExit(run_launcher_safe())
