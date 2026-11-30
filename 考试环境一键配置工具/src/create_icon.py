# -*- coding: utf-8 -*-
"""Generate multi-size Windows .ico for the exam prep tool."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw


def rounded_rect(draw: ImageDraw.ImageDraw, box, radius: int, fill) -> None:
    x0, y0, x1, y1 = box
    draw.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill)


def make_base(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # Background circle
    pad = size // 32
    d.ellipse([pad, pad, size - pad - 1, size - pad - 1], fill=(26, 86, 219, 255))

    # Inner soft ring
    ring = size // 18
    d.ellipse(
        [pad + ring, pad + ring, size - pad - ring - 1, size - pad - ring - 1],
        outline=(219, 234, 254, 255),
        width=max(2, size // 64),
    )

    # Clipboard body
    bw = int(size * 0.46)
    bh = int(size * 0.54)
    bx0 = (size - bw) // 2
    by0 = int(size * 0.24)
    bx1, by1 = bx0 + bw, by0 + bh
    rounded_rect(d, (bx0, by0, bx1, by1), radius=size // 16, fill=(255, 255, 255, 255))

    # Clip at top
    cw = int(bw * 0.42)
    ch = int(size * 0.10)
    cx0 = (size - cw) // 2
    cy0 = by0 - ch // 2
    rounded_rect(d, (cx0, cy0, cx0 + cw, cy0 + ch), radius=size // 28, fill=(191, 219, 254, 255))
    rounded_rect(
        d,
        (cx0 + cw // 5, cy0 + ch // 4, cx0 + cw - cw // 5, cy0 + ch - ch // 5),
        radius=size // 40,
        fill=(37, 99, 235, 255),
    )

    # Lines on clipboard
    line_color = (148, 163, 184, 255)
    lx0 = bx0 + int(bw * 0.18)
    lx1 = bx1 - int(bw * 0.18)
    for i in range(3):
        y = by0 + int(bh * (0.38 + i * 0.16))
        d.line([(lx0, y), (lx1, y)], fill=line_color, width=max(2, size // 48))

    # Green check mark badge
    r = int(size * 0.16)
    cx = bx1 - r // 3
    cy = by1 - r // 3
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(22, 163, 74, 255))
    # check
    s = r * 0.55
    p1 = (cx - s * 0.55, cy + s * 0.05)
    p2 = (cx - s * 0.1, cy + s * 0.5)
    p3 = (cx + s * 0.65, cy - s * 0.45)
    d.line([p1, p2, p3], fill=(255, 255, 255, 255), width=max(3, size // 28))

    # slight wifi arc (exam network ready)
    arc_color = (191, 219, 254, 220)
    for i, scale in enumerate((0.55, 0.38, 0.22)):
        rr = int(size * scale * 0.22)
        ox = int(size * 0.28)
        oy = int(size * 0.72)
        bbox = [ox - rr, oy - rr, ox + rr, oy + rr]
        d.arc(bbox, start=220, end=320, fill=arc_color, width=max(2, size // 64 - i))
    d.ellipse(
        [int(size * 0.28) - size // 40, int(size * 0.72) - size // 40,
         int(size * 0.28) + size // 40, int(size * 0.72) + size // 40],
        fill=arc_color,
    )

    return img


def main() -> None:
    out = Path(__file__).with_name("app.ico")
    base = make_base(512)
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    images = [base.resize(s, Image.Resampling.LANCZOS) for s in sizes]
    images[0].save(
        out,
        format="ICO",
        sizes=[im.size for im in images],
        append_images=images[1:],
    )
    # also save png preview
    base.save(Path(__file__).with_name("app_icon_preview.png"))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
