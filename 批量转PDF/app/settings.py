from __future__ import annotations

import json
from typing import Any

from .paths import settings_path

DEFAULTS: dict[str, Any] = {
    "window_state": {
        "normal_geometry": {"x": 80, "y": 50, "width": 1180, "height": 760},
        "maximized": False,
    },
    "output_mode": "beside",
    "output_dir": "",
    "paper": "A4",
    "orientation": "auto",
    "fit_one_page": False,
    "overwrite": False,
    "merge_name": "合并文档.pdf",
    "name_order": "asc",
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
    if isinstance(data, dict):
        for key, value in data.items():
            if key in merged and key != "window_state":
                merged[key] = value
        if isinstance(data.get("window_state"), dict):
            merged["window_state"].update(data["window_state"])
    return merged


def save_settings(data: dict[str, Any]) -> None:
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def clamp_geometry(geo: dict[str, int], available) -> dict[str, int]:
    width = max(1000, int(geo.get("width") or 1180))
    height = max(760, int(geo.get("height") or 780))
    avail_w = max(640, int(available.width()))
    avail_h = max(480, int(available.height()))
    if width >= int(avail_w * 0.94) and height >= int(avail_h * 0.94):
        width = min(1180, int(avail_w * 0.88))
        height = min(760, int(avail_h * 0.88))
    x = int(geo.get("x") or available.x())
    y = int(geo.get("y") or available.y())
    x = min(max(int(available.x()), x), int(available.x() + avail_w - 200))
    y = min(max(int(available.y()), y), int(available.y() + avail_h - 80))
    width = min(width, avail_w)
    height = min(height, avail_h)
    return {"x": x, "y": y, "width": width, "height": height}
