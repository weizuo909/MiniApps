# -*- coding: utf-8 -*-
"""Package ETaxNav on a local disk, then copy the finished tree back.

Dropbox Files On-Demand turns dist folders into empty reparse points, so
PyInstaller must not write its output directly into the Dropbox tree.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
PY = Path(sys.executable)
STAGE = Path(os.environ.get("TEMP", r"C:\Temp")) / "ETaxNav_pyi"
STAGED_APP = STAGE / "dist" / "ETaxNav"
THEME_REL = Path("_internal") / "customtkinter" / "assets" / "themes" / "blue.json"
PROJECT_ROOT = SRC.parent
DIST_LOCAL = SRC / "dist" / "ETaxNav"


def run(args: list[str], cwd: Path | None = None) -> None:
    print(">", " ".join(args))
    subprocess.run(args, cwd=str(cwd or SRC), check=True)


def wipe(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    if path.exists():
        shutil.rmtree(path)


def copy_tree(src: Path, dst: Path) -> None:
    wipe(dst)
    shutil.copytree(src, dst)


def require_theme(root: Path, label: str) -> Path:
    theme = root / THEME_REL
    if not theme.is_file() or theme.stat().st_size <= 0:
        raise FileNotFoundError(f"Missing CustomTkinter theme after {label}: {theme}")
    return theme


def main() -> int:
    print("[1/4] Generate logo...")
    run([str(PY), str(SRC / "make_logo.py")])

    print(f"[2/4] Stage outside Dropbox: {STAGE}")
    wipe(STAGE)
    STAGE.mkdir(parents=True, exist_ok=True)

    print("[3/4] PyInstaller package...")
    run(
        [
            str(PY),
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(STAGE / "dist"),
            "--workpath",
            str(STAGE / "build"),
            str(SRC / "ETaxNav.spec"),
        ]
    )
    require_theme(STAGED_APP, "build")

    print("[4/4] Copy outputs...")
    DIST_LOCAL.parent.mkdir(parents=True, exist_ok=True)
    copy_tree(STAGED_APP, DIST_LOCAL)
    require_theme(DIST_LOCAL, "copy to project dist")

    shutil.copy2(DIST_LOCAL / "ETaxNav.exe", PROJECT_ROOT / "ETaxNav.exe")
    shutil.copy2(DIST_LOCAL / "ETaxNav.exe", PROJECT_ROOT / "电子税务局导航.exe")
    logo_png = SRC / "assets" / "logo.png"
    logo_ico = SRC / "assets" / "logo.ico"
    if logo_png.is_file():
        shutil.copy2(logo_png, PROJECT_ROOT / "电子税务局导航.png")
        shutil.copy2(logo_png, PROJECT_ROOT / "ETaxNav.png")
    if logo_ico.is_file():
        shutil.copy2(logo_ico, PROJECT_ROOT / "电子税务局导航.ico")
        shutil.copy2(logo_ico, PROJECT_ROOT / "ETaxNav.ico")
    copy_tree(DIST_LOCAL / "_internal", PROJECT_ROOT / "_internal")
    require_theme(PROJECT_ROOT, "copy to project root")

    print()
    print(f"Build OK: {PROJECT_ROOT / '电子税务局导航.exe'}")
    print(f"Also:     {DIST_LOCAL / 'ETaxNav.exe'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as exc:
        print("BUILD FAILED")
        raise SystemExit(exc.returncode) from exc
    except Exception as exc:
        print("BUILD FAILED")
        print(exc)
        raise SystemExit(1) from exc
