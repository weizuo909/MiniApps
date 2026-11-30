from __future__ import annotations

import subprocess
import time
from pathlib import Path

from pywinauto import Desktop

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "dist" / "Excel字段合并.exe"
SHOT = ROOT / "samples" / "_generated" / "ui-smoke.png"


def main() -> None:
    SHOT.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen([str(EXE)])
    win = None
    try:
        deadline = time.time() + 40
        while time.time() < deadline:
            wins = [item for item in Desktop(backend="uia").windows() if item.window_text() == "Excel字段合并"]
            if wins:
                win = wins[-1]
                break
            time.sleep(0.4)
        if win is None:
            raise SystemExit("window not found")
        win.set_focus()
        time.sleep(0.8)
        win.capture_as_image().save(SHOT)
        print(f"title={win.window_text()}")
        print(f"rect={win.rectangle()}")
        print(f"shot={SHOT} size={SHOT.stat().st_size}")
    finally:
        for item in Desktop(backend="uia").windows():
            if item.window_text() == "Excel字段合并":
                try:
                    item.close()
                except Exception:
                    pass
        time.sleep(0.6)
        if proc.poll() is None:
            proc.terminate()


if __name__ == "__main__":
    main()
