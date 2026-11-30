# -*- coding: utf-8 -*-
"""
进程内页面水印（Tk / CustomTkinter）。
密度：稀疏 / 适中 / 稠密（B站弹幕式多条交错）。

用法：
    from page_watermark import attach_page_watermark
    attach_page_watermark(self)
"""

from __future__ import annotations

import tkinter as tk
from typing import Any, Optional


DEFAULT_TEXT = "版权所有 © weizuo909"
DEFAULT_FONT = "微软雅黑"
FALLBACK_FONT = "Microsoft YaHei UI"


def _normalize_density(value: object) -> str:
    if value is None:
        return "sparse"
    s = str(value).strip().lower()
    table = {
        "sparse": "sparse",
        "low": "sparse",
        "稀": "sparse",
        "稀疏": "sparse",
        "medium": "medium",
        "mid": "medium",
        "normal": "medium",
        "适中": "medium",
        "中等": "medium",
        "dense": "dense",
        "high": "dense",
        "稠密": "dense",
        "密集": "dense",
        "密": "dense",
    }
    if s in table:
        return table[s]
    raw = str(value).strip()
    if raw in ("稀疏", "适中", "稠密"):
        return {"稀疏": "sparse", "适中": "medium", "稠密": "dense"}[raw]
    return "sparse"


def _sparse_positions(
    w: int,
    h: int,
    max_marks: int = 2,
    angle: float = -30.0,
) -> list[tuple[float, float]]:
    n = max(1, min(3, int(max_marks or 2)))
    area = max(1, int(w) * int(h))
    if area < 560 * 360:
        n = 1
    elif area < 1100 * 700:
        n = min(n, 2)
    if n == 1:
        return [(0.50, 0.50)]
    try:
        a = float(0.0 if angle is None else angle)
    except (TypeError, ValueError):
        a = 0.0
    if abs(a) < 8:
        if n == 2:
            return [(0.50, 0.18), (0.50, 0.82)]
        return [(0.22, 0.16), (0.78, 0.16), (0.50, 0.86)]
    if a < 0:
        if n == 2:
            return [(0.82, 0.16), (0.18, 0.84)]
        return [(0.84, 0.14), (0.16, 0.48), (0.80, 0.88)]
    if n == 2:
        return [(0.18, 0.16), (0.82, 0.84)]
    return [(0.16, 0.14), (0.84, 0.48), (0.20, 0.88)]


def _danmaku_layout(
    w: int,
    h: int,
    text_w: int,
    font_size: int,
    density: str,
) -> list[tuple[float, float, float]]:
    """
    返回 (x, y, angle_offset) 列表。
    步长按文案宽/字号，不按旋转外接框（修复稠密只有 1～2 条）。
    """
    dens = _normalize_density(density)
    tw = max(48, int(text_w))
    fs = max(12, int(font_size))
    if dens == "medium":
        step_x = max(int(tw * 0.72), 140)
        step_y = max(int(fs * 2.6), 52)
        max_marks = 100
        angle_jitters = (-12.0, -6.0, 0.0, 6.0, 12.0)
    else:
        step_x = max(int(tw * 0.48), 90)
        step_y = max(int(fs * 1.75), 36)
        max_marks = 200
        angle_jitters = (-16.0, -8.0, 0.0, 8.0, 16.0)

    out: list[tuple[float, float, float]] = []
    row = 0
    y = step_y * 0.35
    while y < h + step_y:
        x_off = (step_x / 2) if (row % 2) else 0
        x = step_x * 0.15 + x_off
        col = 0
        while x < w + step_x / 2:
            da = angle_jitters[(row + col) % len(angle_jitters)]
            out.append((x, y, da))
            if len(out) >= max_marks:
                return out
            x += step_x
            col += 1
        y += step_y
        row += 1
        if row > 120:
            break
    return out


def attach_page_watermark(
    root: Any,
    text: str = DEFAULT_TEXT,
    *,
    color: str = "#A8B4C4",
    opacity_hint: float = 0.16,
    angle: float = -30.0,
    font_family: str = DEFAULT_FONT,
    font_size: int = 28,
    max_marks: int = 2,
    density: str = "sparse",
    gap_x: int = 960,
    gap_y: int = 560,
) -> Optional[tk.Canvas]:
    try:
        widget = root
        dens = _normalize_density(density)
        op = max(0.02, min(0.70, float(opacity_hint)))
        if color == "#A8B4C4" or not color:
            base = int(120 + op * 100)
            base = max(100, min(210, base))
            fill = f"#{base:02x}{min(base + 6, 220):02x}{min(base + 14, 230):02x}"
        else:
            fill = color

        try:
            base_angle = float(0.0 if angle is None else angle)
        except (TypeError, ValueError):
            base_angle = -30.0

        canvas = tk.Canvas(
            widget,
            highlightthickness=0,
            bd=0,
            bg=getattr(root, "_fg_color", None) and _ctk_color(root) or "#0B1220",
        )
        try:
            canvas.configure(bg=_guess_bg(widget))
        except Exception:
            pass

        canvas.place(relx=0, rely=0, relwidth=1, relheight=1)

        def send_to_back(_event=None):
            try:
                canvas.lower()
            except Exception:
                pass
            try:
                parent = canvas.master
                for child in parent.winfo_children():
                    if child is canvas:
                        continue
                    try:
                        child.lift()
                    except Exception:
                        pass
            except Exception:
                pass

        send_to_back()
        state = {"ids": [], "w": 0, "h": 0}

        def redraw(_event=None):
            try:
                w = max(int(canvas.winfo_width()), 1)
                h = max(int(canvas.winfo_height()), 1)
            except Exception:
                return
            if w < 20 or h < 20:
                return
            if w == state["w"] and h == state["h"] and state["ids"]:
                send_to_back()
                return
            state["w"], state["h"] = w, h
            canvas.delete("wm")
            state["ids"].clear()

            size = max(10, min(120, int(font_size)))
            fam = (font_family or DEFAULT_FONT).strip() or DEFAULT_FONT
            font_try = [
                (fam, size),
                ("微软雅黑", size),
                (FALLBACK_FONT, size),
                ("Microsoft YaHei", size),
                ("SimHei", size),
            ]
            body = (text or "").strip() or " "
            # 估算文案像素宽（不依赖旋转外接）
            text_w = max(48, int(len(body) * size * 0.92))

            if dens == "sparse":
                items = [
                    (w * fx, h * fy, 0.0)
                    for fx, fy in _sparse_positions(w, h, max_marks, angle=base_angle)
                ]
            else:
                items = _danmaku_layout(w, h, text_w, size, dens)

            for x, y, da in items:
                ang = base_angle + (da if dens != "sparse" else 0.0)
                item = None
                for font in font_try:
                    try:
                        item = canvas.create_text(
                            x, y, text=body, fill=fill, font=font, angle=ang, tags=("wm",)
                        )
                        break
                    except tk.TclError:
                        try:
                            item = canvas.create_text(
                                x, y, text=body, fill=fill, font=font, tags=("wm",)
                            )
                            break
                        except tk.TclError:
                            continue
                if item is not None:
                    state["ids"].append(item)

            send_to_back()

        def on_map(_event=None):
            canvas.after(50, redraw)
            send_to_back()

        canvas.bind("<Configure>", redraw)
        widget.bind("<Configure>", lambda e: canvas.after(30, redraw), add="+")
        widget.after(50, send_to_back)
        widget.after(100, redraw)
        widget.after(200, send_to_back)
        widget.after(400, on_map)

        def pass_click(event):
            send_to_back()
            try:
                below = canvas.winfo_containing(event.x_root, event.y_root)
                if below and below is not canvas:
                    below.event_generate(
                        "<Button-1>",
                        x=event.x_root - below.winfo_rootx(),
                        y=event.y_root - below.winfo_rooty(),
                    )
            except Exception:
                pass
            return "break"

        for seq in ("<Button-1>", "<Button-2>", "<Button-3>", "<MouseWheel>", "<B1-Motion>"):
            canvas.bind(seq, pass_click)

        setattr(root, "_zh_page_watermark_canvas", canvas)
        setattr(root, "_zh_page_watermark_text", text)
        setattr(root, "_zh_page_watermark_send_back", send_to_back)
        setattr(root, "_zh_page_watermark_density", dens)
        return canvas
    except Exception:
        return None


def _guess_bg(widget) -> str:
    try:
        bg = widget.cget("bg")
        if bg:
            return bg
    except Exception:
        pass
    try:
        fg = widget.cget("fg_color")
        if isinstance(fg, (list, tuple)):
            return fg[1] if len(fg) > 1 else fg[0]
        if isinstance(fg, str) and fg.startswith("#"):
            return fg
    except Exception:
        pass
    return "#0B1220"


def _ctk_color(root) -> str:
    try:
        c = root.cget("fg_color")
        if isinstance(c, (list, tuple)):
            return c[-1]
        if isinstance(c, str):
            return c
    except Exception:
        pass
    return "#0B1220"
