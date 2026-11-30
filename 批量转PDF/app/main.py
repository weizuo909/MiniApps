from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")

from app import APP_NAME, __version__
from app.engine.batch import run_batch
from app.engine.files import collect_files
from app.engine.models import JobSpec, Options, kind_of


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--convert"]:
        return cli_convert(args[1:])
    return gui_main()


def cli_convert(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog=f"{APP_NAME} --convert")
    parser.add_argument("paths", nargs="+", help="文件或文件夹")
    parser.add_argument("--out", required=True, help="输出目录")
    parser.add_argument("--merge", action="store_true", help="转换后合并为一个 PDF")
    parser.add_argument("--paper", default="A4", choices=["A4", "A3", "Letter"])
    parser.add_argument("--orientation", default="auto", choices=["auto", "portrait", "landscape"])
    parser.add_argument("--fit-one-page", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--merge-name", default="合并文档.pdf")
    parser.add_argument("--sheets", default="", help="Excel 工作表，逗号分隔；留空则导出可见表")
    parsed = parser.parse_args(argv)
    files, notes = collect_files([Path(path) for path in parsed.paths])
    for note in notes:
        print(note)
    if not files:
        print("没有可转换的文件。")
        return 1
    selected = [part.strip() for part in parsed.sheets.split(",") if part.strip()] or None
    jobs = []
    for path in files:
        kind = kind_of(path)
        if kind is None:
            continue
        jobs.append(
            JobSpec(
                job_id=uuid.uuid4().hex[:10],
                source=path,
                kind=kind,
                selected_sheets=selected if kind == "excel" else None,
            )
        )
    out_dir = Path(parsed.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = run_batch(
        jobs,
        Options(
            output_dir=out_dir,
            paper=parsed.paper,
            orientation=parsed.orientation,
            fit_one_page=parsed.fit_one_page,
            overwrite=parsed.overwrite,
            merge=parsed.merge,
            merge_name=parsed.merge_name,
        ),
        on_log=print,
    )
    report = {
        "version": __version__,
        "ok": result.fail_count == 0 and not result.cancelled and result.ok_count == len(jobs),
        "merged": str(result.merged) if result.merged else "",
        "merge_pages": result.merge_pages,
        "merge_message": result.merge_message,
        "files": [
            {
                "source": str(item.source),
                "ok": item.ok,
                "output": str(item.output) if item.output else "",
                "pages": item.pages,
                "message": item.message,
            }
            for item in result.files
        ],
    }
    report_path = out_dir / "转换结果.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(report_path)
    return 0 if report["ok"] else 1


def gui_main() -> int:
    import ctypes

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication

    from app.paths import icon_path
    from app.ui.window import MainWindow

    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MiniApps.BatchToPdf")
    except Exception:
        pass
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setApplicationName(APP_NAME)
    app = QApplication(sys.argv)
    app.setApplicationDisplayName(APP_NAME)
    icon = icon_path()
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
