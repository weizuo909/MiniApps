# -*- coding: utf-8 -*-
"""生成电子税务局导航 Logo / ICO。

不使用官方税徽（税总函〔2014〕78号：税徽版权归税务总局，仅限税务系统标识）。
本图是自有图标：税务红圆底 + 金边 + 「税」字。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

RED = (196, 22, 28, 255)
GOLD = (232, 196, 72, 255)
GOLD_SOFT = (252, 228, 140, 255)
FONT_CANDIDATES = [
    (r"C:\Windows\Fonts\msyhbd.ttc", 0),
    (r"C:\Windows\Fonts\msyh.ttc", 0),
    (r"C:\Windows\Fonts\simhei.ttf", 0),
]


def _font(size: int) -> ImageFont.FreeTypeFont:
    last_error: Exception | None = None
    for path, index in FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size=size, index=index)
        except OSError as exc:
            last_error = exc
    raise RuntimeError(f"No Chinese font found: {last_error}")


def create_logo(size: int = 512) -> Image.Image:
    # Draw large then downscale so the circle and 税 stay crisp.
    scale = 4 if size >= 128 else max(4, 512 // max(size, 16))
    canvas = size * scale
    img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    pad = int(canvas * 0.04)
    outer = [pad, pad, canvas - pad - 1, canvas - pad - 1]
    ring = max(2 * scale, int(canvas * 0.045))
    inner = [pad + ring, pad + ring, canvas - pad - ring - 1, canvas - pad - ring - 1]

    d.ellipse(outer, fill=GOLD)
    d.ellipse(inner, fill=RED)

    # Inner hairline
    hair = max(scale, int(canvas * 0.012))
    d.ellipse(
        [inner[0] + hair, inner[1] + hair, inner[2] - hair, inner[3] - hair],
        outline=GOLD_SOFT,
        width=max(scale, int(canvas * 0.008)),
    )

    cx = cy = canvas / 2
    font = _font(int(canvas * 0.52))
    d.text((cx, cy - canvas * 0.012), "税", font=font, fill=GOLD_SOFT, anchor="mm")

    out = img.resize((size, size), Image.Resampling.LANCZOS)
    if size <= 32:
        # Tiny icons: slight contrast punch after downscale.
        return out.filter(ImageFilter.UnsharpMask(radius=0.6, percent=80, threshold=1))
    return out


def save_all(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    logo = create_logo(512)
    png_path = out_dir / "logo.png"
    logo.save(png_path, "PNG")

    sizes = [16, 24, 32, 48, 64, 128, 256]
    icons = [create_logo(s) for s in sizes]
    ico_path = out_dir / "logo.ico"
    icons[-1].save(
        ico_path,
        format="ICO",
        sizes=[(s, s) for s in sizes],
        append_images=icons[:-1],
    )
    print(f"Saved: {png_path}")
    print(f"Saved: {ico_path}")


if __name__ == "__main__":
    save_all(Path(__file__).resolve().parent / "assets")
