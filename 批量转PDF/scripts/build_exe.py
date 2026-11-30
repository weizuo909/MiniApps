"""Package the app. Invoked with a Unicode-capable Python so the exe name stays intact."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "批量转PDF"


def main() -> None:
    subprocess.check_call(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--windowed",
            "--onedir",
            "--name",
            APP_NAME,
            "--icon",
            str(ROOT / "app" / "assets" / "app.ico"),
            "--paths",
            str(ROOT),
            "--add-data",
            str(ROOT / "app" / "assets" / "app.ico") + ";assets",
            "--add-data",
            str(ROOT / "app" / "assets" / "logo.png") + ";assets",
            "--add-data",
            str(ROOT / "app" / "assets" / "logo-256.png") + ";assets",
            "--hidden-import",
            "win32com",
            "--hidden-import",
            "win32com.client",
            "--hidden-import",
            "pythoncom",
            "--hidden-import",
            "win32timezone",
            "--hidden-import",
            "xlrd",
            "--collect-submodules",
            "win32com",
            "--exclude-module",
            "matplotlib",
            "--exclude-module",
            "scipy",
            "--exclude-module",
            "pytest",
            "--exclude-module",
            "pandas",
            "--exclude-module",
            "numpy",
            "--exclude-module",
            "tkinter",
            "--distpath",
            str(ROOT / "dist"),
            "--workpath",
            str(ROOT / "build"),
            "--specpath",
            str(ROOT),
            str(ROOT / "run.py"),
        ],
        cwd=ROOT,
    )
    subprocess.check_call([sys.executable, str(ROOT / "scripts" / "make_samples.py")])
    folder = ROOT / "dist" / APP_NAME
    exe = folder / f"{APP_NAME}.exe"
    if not exe.exists():
        raise SystemExit(f"exe not found: {exe}")
    shutil.copyfile(ROOT / "使用说明.txt", folder / "使用说明.txt")
    sample_dest = folder / "samples"
    if sample_dest.exists():
        shutil.rmtree(sample_dest)
    shutil.copytree(ROOT / "samples", sample_dest)
    print(exe)
    print(exe.stat().st_size)


if __name__ == "__main__":
    main()
