# -*- coding: utf-8 -*-
"""Generate multi-size Windows .ico for the environment preinstall tool."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


def rounded_rect(draw: ImageDraw.ImageDraw, box, radius: int, fill) -> None:
    draw.rounded_rectangle(list(box), radius=radius, fill=fill)


def make_base(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = size // 32
    d.ellipse([pad, pad, size - pad - 1, size - pad - 1], fill=(15, 118, 110, 255))
    ring = size // 18
    d.ellipse(
        [pad + ring, pad + ring, size - pad - ring - 1, size - pad - ring - 1],
        outline=(204, 251, 241, 255),
        width=max(2, size // 64),
    )

    # Toolbox body
    bw = int(size * 0.50)
    bh = int(size * 0.36)
    bx0 = (size - bw) // 2
    by0 = int(size * 0.34)
    rounded_rect(d, (bx0, by0, bx0 + bw, by0 + bh), radius=size // 18, fill=(255, 255, 255, 255))
    handle_w = int(bw * 0.42)
    handle_h = int(size * 0.10)
    hx0 = (size - handle_w) // 2
    hy0 = by0 - int(handle_h * 0.55)
    d.rounded_rectangle(
        [hx0, hy0, hx0 + handle_w, hy0 + handle_h],
        radius=size // 24,
        outline=(13, 148, 136, 255),
        width=max(3, size // 42),
    )

    # Check badge
    badge = int(size * 0.28)
    cx0 = bx0 + bw - int(badge * 0.55)
    cy0 = by0 + bh - int(badge * 0.55)
    d.ellipse([cx0, cy0, cx0 + badge, cy0 + badge], fill=(22, 163, 74, 255))
    # Check mark
    w = max(4, size // 36)
    p1 = (cx0 + int(badge * 0.24), cy0 + int(badge * 0.52))
    p2 = (cx0 + int(badge * 0.44), cy0 + int(badge * 0.72))
    p3 = (cx0 + int(badge * 0.78), cy0 + int(badge * 0.30))
    d.line([p1, p2, p3], fill=(255, 255, 255, 255), width=w, joint="curve")
    return img


def main() -> None:
    root = Path(__file__).resolve().parent
    base = make_base(512)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = [base.resize((n, n), Image.Resampling.LANCZOS) for n in sizes]
    ico = root / "app.ico"
    png = root / "app.png"
    images[-1].save(png)
    images[0].save(ico, sizes=[(n, n) for n in sizes], format="ICO")
    print(f"wrote {ico}")
    print(f"wrote {png}")


if __name__ == "__main__":
    main()
