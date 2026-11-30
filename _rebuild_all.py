# -*- coding: utf-8 -*-
"""
批量重新打包 MiniApps。

规则：
- 若存在 *.zhstamp.json：只更新 *.zhcore.exe 与依赖目录，不覆盖钢印启动器小 exe
- 否则：按正常产品名写入 exe
- PromptBook Studio 无源码，跳过
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = Path(sys.executable)
LOG = ROOT / "_rebuild_all.log"


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def run(cmd: list[str] | str, cwd: Path, shell: bool = False) -> None:
    log(f"$ ({cwd.name}) {cmd if isinstance(cmd, str) else ' '.join(cmd)}")
    r = subprocess.run(
        cmd,
        cwd=str(cwd),
        shell=shell,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {cmd}")


def ensure_py() -> Path:
    if PY.is_file():
        return PY
    which = shutil.which("python")
    if not which:
        raise FileNotFoundError("Python not found")
    return Path(which)


def copy_tree(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def stamp_paths(app_dir: Path, product: str) -> tuple[Path | None, Path]:
    cfg = app_dir / f"{product}.zhstamp.json"
    if cfg.is_file():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            core_name = data.get("core") or f"{product}.zhcore.exe"
        except Exception:
            core_name = f"{product}.zhcore.exe"
        return cfg, app_dir / core_name
    return None, app_dir / f"{product}.exe"


def deploy_file(src_exe: Path, app_dir: Path, product: str) -> Path:
    cfg, dest = stamp_paths(app_dir, product)
    app_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_exe, dest)
    mode = "zhcore" if cfg else "exe"
    log(f"  deploy [{mode}] {src_exe.name} -> {dest.name} ({dest.stat().st_size:,} bytes)")
    return dest


def deploy_onedir(dist_dir: Path, dist_exe_name: str, app_dir: Path, product: str) -> None:
    src_exe = dist_dir / dist_exe_name
    if not src_exe.is_file():
        raise FileNotFoundError(src_exe)
    deploy_file(src_exe, app_dir, product)
    src_internal = dist_dir / "_internal"
    if src_internal.is_dir():
        dst_internal = app_dir / "_internal"
        log(f"  deploy _internal -> {dst_internal}")
        copy_tree(src_internal, dst_internal)


def copy_icons(src_assets: Path, app_dir: Path, product: str) -> None:
    for src_name, dst_name in (
        ("logo.png", f"{product}.png"),
        ("logo.ico", f"{product}.ico"),
    ):
        src = src_assets / src_name
        if src.is_file():
            shutil.copy2(src, app_dir / dst_name)


@dataclass
class Job:
    product: str
    src_rel: str
    kind: str  # py_onedir | py_onefile | dotnet
    dist_name: str = ""
    entry: str = "main.py"
    extra_args: list[str] = field(default_factory=list)
    need_logo: bool = True
    pre_cmds: list[list[str]] = field(default_factory=list)
    post_verify: list[str] | None = None


JOBS: list[Job] = [
    Job(
        product="版权钢印",
        src_rel="版权钢印/src",
        kind="py_onefile",
        dist_name="ZhStamp",
        extra_args=[
            "--hidden-import", "customtkinter",
            "--hidden-import", "PIL",
            "--hidden-import", "page_watermark",
            "--hidden-import", "stamp_engine",
            "--hidden-import", "launcher",
            "--hidden-import", "watermark_overlay",
            "--hidden-import", "manifest_util",
            "--collect-all", "customtkinter",
        ],
    ),
    Job(
        product="凑数大师",
        src_rel="凑数大师/src",
        kind="py_onedir",
        dist_name="SumCombo",
        extra_args=[
            "--hidden-import", "customtkinter",
            "--hidden-import", "PIL",
            "--hidden-import", "openpyxl",
            "--collect-all", "customtkinter",
        ],
    ),
    Job(
        product="电子税务局导航",
        src_rel="电子税务局导航/src",
        kind="py_onedir",
        dist_name="ETaxNav",
        extra_args=[
            "--hidden-import", "customtkinter",
            "--hidden-import", "PIL",
            "--hidden-import", "data",
            "--collect-all", "customtkinter",
        ],
    ),
    Job(
        product="批量重命名工具",
        src_rel="批量重命名工具/src",
        kind="py_onedir",
        dist_name="BatchRename",
        extra_args=[
            "--hidden-import", "customtkinter",
            "--hidden-import", "PIL",
            "--hidden-import", "tkinterdnd2",
            "--collect-all", "customtkinter",
            "--collect-all", "tkinterdnd2",
        ],
    ),
    Job(
        product="屏幕录制工具",
        src_rel="屏幕录制工具/src",
        kind="py_onedir",
        dist_name="ScreenRecorder",
        need_logo=True,
        pre_cmds=[["-m", "unittest", "discover", "-s", "tests", "-v"]],
        extra_args=[
            "--hidden-import", "mss",
            "--hidden-import", "cv2",
            "--hidden-import", "sounddevice",
            "--hidden-import", "soundcard",
            "--hidden-import", "soundfile",
            "--hidden-import", "imageio_ffmpeg",
            "--hidden-import", "numpy",
            "--hidden-import", "win32gui",
            "--hidden-import", "win32con",
            "--hidden-import", "win32process",
            "--collect-all", "imageio_ffmpeg",
        ],
        post_verify=["verify_build.py", r"dist\ScreenRecorder\ScreenRecorder.exe"],
    ),
    Job(
        product="文字批量替换工具",
        src_rel="文字批量替换工具/src",
        kind="py_onefile",
        dist_name="文字批量替换工具",
        extra_args=[
            "--hidden-import", "tkinterdnd2",
            "--hidden-import", "win32com",
            "--hidden-import", "win32com.client",
            "--hidden-import", "pythoncom",
            "--hidden-import", "pywintypes",
            "--collect-all", "customtkinter",
            "--collect-all", "tkinterdnd2",
            "--exclude-module", "torch",
            "--exclude-module", "torchvision",
            "--exclude-module", "torchaudio",
            "--exclude-module", "tensorflow",
            "--exclude-module", "scipy",
            "--exclude-module", "pandas",
            "--exclude-module", "matplotlib",
            "--exclude-module", "onnxruntime",
            "--exclude-module", "sympy",
            "--exclude-module", "pytest",
            "--exclude-module", "IPython",
            "--exclude-module", "notebook",
            "--exclude-module", "cv2",
            "--exclude-module", "sklearn",
            "--exclude-module", "transformers",
            "--exclude-module", "numba",
            "--exclude-module", "llvmlite",
            "--exclude-module", "openpyxl",
            "--exclude-module", "docx",
        ],
    ),
    Job(
        product="Excel底色清除工具",
        src_rel="Excel底色清除工具/src",
        kind="py_onefile",
        dist_name="Excel底色清除工具",
        entry="clear_excel_fill.py",
        need_logo=False,
        extra_args=[
            "--hidden-import", "lxml.etree",
            "--collect-all", "lxml",
        ],
    ),
    Job(
        product="Windows更新卫士",
        src_rel="Windows更新卫士/src",
        kind="py_onedir",
        dist_name="Windows更新卫士",
        extra_args=[
            "--uac-admin",
            "--hidden-import", "customtkinter",
            "--hidden-import", "PIL",
            "--collect-all", "customtkinter",
        ],
    ),
    Job(
        product="WPS图片转浮动",
        src_rel="WPS图片转浮动/src",
        kind="py_onefile",
        dist_name="WPS图片转浮动",
        extra_args=[
            "--hidden-import", "lxml.etree",
            "--collect-all", "lxml",
        ],
    ),
    Job(
        product="OCR智能识别",
        src_rel="OCR智能识别/src",
        kind="dotnet",
        dist_name="OCR智能识别",
        need_logo=False,
    ),
]


def build_py(job: Job, py: Path) -> None:
    src = ROOT / job.src_rel
    app_dir = src.parent
    assets = src / "assets"
    icon = assets / "logo.ico"

    for cmd in job.pre_cmds:
        run([str(py), *cmd], cwd=src)

    if job.need_logo and (src / "make_logo.py").is_file():
        run([str(py), "make_logo.py"], cwd=src)

    cmd = [
        str(py), "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--name", job.dist_name,
        "--windowed",
    ]
    if job.kind == "py_onefile":
        cmd.append("--onefile")
    if icon.is_file():
        cmd.extend(["--icon", str(icon)])
    if assets.is_dir():
        cmd.extend(["--add-data", "assets;assets"])
    cmd.extend(job.extra_args)
    cmd.append(job.entry)
    run(cmd, cwd=src)

    if job.post_verify:
        run([str(py), *job.post_verify], cwd=src)

    if job.kind == "py_onefile":
        src_exe = src / "dist" / f"{job.dist_name}.exe"
        deploy_file(src_exe, app_dir, job.product)
    else:
        dist_dir = src / "dist" / job.dist_name
        deploy_onedir(dist_dir, f"{job.dist_name}.exe", app_dir, job.product)

    if assets.is_dir():
        copy_icons(assets, app_dir, job.product)

    # 版权钢印额外产物：轻量 RT
    if job.product == "版权钢印":
        run(
            [
                str(py), "-m", "PyInstaller",
                "--noconfirm", "--clean",
                "--name", "ZhStampRT",
                "--onefile", "--windowed",
                "--icon", str(icon),
                "--hidden-import", "PIL",
                "--hidden-import", "stamp_engine",
                "--hidden-import", "launcher",
                "--hidden-import", "watermark_overlay",
                "launcher_main.py",
            ],
            cwd=src,
        )
        rt = src / "dist" / "ZhStampRT.exe"
        if rt.is_file():
            shutil.copy2(rt, app_dir / "zhstamp_rt.exe")
            log(f"  deploy zhstamp_rt.exe ({rt.stat().st_size:,} bytes)")


def build_dotnet(job: Job) -> None:
    src = ROOT / job.src_rel
    app_dir = src.parent
    pub = src / "publish"
    if pub.exists():
        shutil.rmtree(pub)

    run(
        [
            "dotnet", "publish", "OcrMiniApp.csproj",
            "-c", "Release",
            "-r", "win-x64",
            "--self-contained", "true",
            "-o", str(pub),
            "-p:PublishSingleFile=false",
        ],
        cwd=src,
    )

    # Aspose 依赖与许可证（与原 build.ps1 一致）
    aspose_root = Path.home() / "Documents" / "Aspose库"
    aspose_ocr = aspose_root / "Aspose.OCR_for_.net_v26.5.0"
    aspose_words = aspose_root / "Aspose.Words_for_.net_v26.6.0"
    for lic in (
        aspose_ocr / "Aspose.Total.NET.lic",
        aspose_words / "Aspose.Total.NET.lic",
        aspose_root / "Aspose.Cells_for_.net_v26.6.0" / "Aspose.Total.NET.lic",
    ):
        if lic.is_file():
            shutil.copy2(lic, pub / lic.name)
            log(f"  license: {lic.name}")
            break
    for name in (
        "Aspose.PDF.dll",
        "Aspose.AI.LLM.dll",
        "Aspose.OCR.dll",
        "Aspose.Drawing.Common.dll",
    ):
        src_dll = aspose_ocr / "netstandard2.0" / name
        if src_dll.is_file():
            shutil.copy2(src_dll, pub / name)
            log(f"  ocr dep: {name}")
    words = aspose_words / "net8.0" / "Aspose.Words.dll"
    if words.is_file():
        shutil.copy2(words, pub / "Aspose.Words.dll")
        log("  words: Aspose.Words.dll")

    # 查找主 exe（发布目录中的 OCR智能识别.exe / OcrMiniApp.exe）
    candidates = list(pub.glob("*.exe"))
    main = None
    for prefer in (job.product + ".exe", "OcrMiniApp.exe"):
        p = pub / prefer
        if p.is_file():
            main = p
            break
    if main is None:
        mains = [p for p in candidates if p.name.lower() not in {"createdump.exe"}]
        if not mains:
            raise FileNotFoundError("OCR publish exe not found")
        main = max(mains, key=lambda p: p.stat().st_size)

    cfg, core_dest = stamp_paths(app_dir, job.product)
    # 复制全部依赖，但主 exe 走 zhcore；不覆盖钢印启动器
    for item in pub.iterdir():
        if item.name == main.name:
            continue
        if item.name == f"{job.product}.exe" and cfg is not None:
            # 发布产物若与启动器同名，跳过以免冲掉钢印壳
            continue
        dest = app_dir / item.name
        if item.is_dir():
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)

    shutil.copy2(main, core_dest if cfg else app_dir / f"{job.product}.exe")
    log(f"  deploy OCR core -> {(core_dest if cfg else app_dir / (job.product + '.exe')).name} ({main.stat().st_size:,})")

    ico = pub / "assets" / "app.ico"
    if ico.is_file():
        shutil.copy2(ico, app_dir / f"{job.product}.ico")


def main() -> int:
    if LOG.exists():
        LOG.unlink()
    py = ensure_py()
    log(f"ROOT={ROOT}")
    log(f"PY={py}")
    log(f"jobs={len(JOBS)}")

    results: list[tuple[str, str, str]] = []
    t0 = time.time()
    for i, job in enumerate(JOBS, 1):
        log("=" * 60)
        log(f"[{i}/{len(JOBS)}] BUILD {job.product} ({job.kind})")
        started = time.time()
        try:
            if job.kind in {"py_onedir", "py_onefile"}:
                build_py(job, py)
            elif job.kind == "dotnet":
                build_dotnet(job)
            else:
                raise ValueError(job.kind)
            elapsed = time.time() - started
            log(f"OK {job.product} in {elapsed:.1f}s")
            results.append((job.product, "OK", f"{elapsed:.1f}s"))
        except Exception as e:
            elapsed = time.time() - started
            log(f"FAIL {job.product}: {e}")
            results.append((job.product, "FAIL", str(e)))

    log("=" * 60)
    log("SUMMARY")
    ok = sum(1 for _, s, _ in results if s == "OK")
    for name, status, info in results:
        log(f"  [{status}] {name} — {info}")
    log(f"done {ok}/{len(results)} ok, total {time.time() - t0:.1f}s")
    log(f"log file: {LOG}")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
