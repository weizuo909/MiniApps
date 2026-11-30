from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .paths import settings_path

DEFAULTS: dict[str, Any] = {
    "window_state": {
        "normal_geometry": {"x": 80, "y": 60, "width": 1280, "height": 800},
        "maximized": False,
    },
    "last_output_dir": "",
    "header_row": 1,
    "auto_header": False,
    "mode": "stack",
    "join_how": "left",
    "skip_empty_rows": True,
    "add_source_file": True,
    "add_source_sheet": True,
    "drop_duplicates": False,
}


def load_settings() -> dict[str, Any]:
    path = settings_path()
    if not path.exists():
        return json.loads(json.dumps(DEFAULTS))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return json.loads(json.dumps(DEFAULTS))
    merged = json.loads(json.dumps(DEFAULTS))
    merged.update({key: value for key, value in data.items() if key in DEFAULTS})
    if isinstance(data.get("window_state"), dict):
        merged["window_state"].update(data["window_state"])
    return merged


def save_settings(data: dict[str, Any]) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def clamp_geometry(geo: dict[str, int], available) -> dict[str, int]:
    width = max(1020, int(geo.get("width") or 1280))
    height = max(680, int(geo.get("height") or 800))
    avail_w = max(640, int(available.width()))
    avail_h = max(480, int(available.height()))
    if width >= int(avail_w * 0.94) and height >= int(avail_h * 0.94):
        width = min(1280, int(avail_w * 0.88))
        height = min(800, int(avail_h * 0.88))
    x = int(geo.get("x") or available.x())
    y = int(geo.get("y") or available.y())
    x = min(max(int(available.x()), x), int(available.x() + avail_w - 200))
    y = min(max(int(available.y()), y), int(available.y() + avail_h - 80))
    width = min(width, avail_w)
    height = min(height, avail_h)
    return {"x": x, "y": y, "width": width, "height": height}
