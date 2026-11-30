from __future__ import annotations

import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "assets"
    return Path(__file__).resolve().parent / "assets"


def logo_path() -> Path:
    for name in ("logo-256.png", "logo.png"):
        candidate = resource_dir() / name
        if candidate.exists():
            return candidate
    return resource_dir() / "logo.png"


def icon_path() -> Path:
    ico = resource_dir() / "app.ico"
    return ico if ico.exists() else logo_path()


def settings_path() -> Path:
    override = os.environ.get("BATCHPDF_SETTINGS")
    if override:
        path = Path(override)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
    root = Path.home() / "AppData" / "Roaming" / APP_SETTINGS_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root / "settings.json"


APP_SETTINGS_DIR = "BatchToPdf"
