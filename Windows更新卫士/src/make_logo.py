# -*- coding: utf-8 -*-
"""生成 Windows更新卫士 Logo / ICO"""

import math
from pathlib import Path

from PIL import Image, ImageDraw


def _rounded_rect(draw, xy, radius, fill):
    draw.rounded_rectangle(xy, radius=radius, fill=fill)


def create_logo(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 背景圆形渐变感：深蓝底
    margin = size // 32
    # 外圈光晕
    d.ellipse(
        [margin, margin, size - margin, size - margin],
        fill=(15, 23, 42, 255),
    )
    # 内圈
    m2 = size // 10
    d.ellipse(
        [m2, m2, size - m2, size - m2],
        fill=(30, 58, 95, 255),
    )

    # 盾牌
    cx, cy = size // 2, size // 2
    s = size * 0.38
    shield = [
        (cx, cy - s * 0.95),
        (cx + s * 0.85, cy - s * 0.55),
        (cx + s * 0.78, cy + s * 0.15),
        (cx, cy + s * 0.95),
        (cx - s * 0.78, cy + s * 0.15),
        (cx - s * 0.85, cy - s * 0.55),
    ]
    d.polygon(shield, fill=(14, 165, 233, 255))  # sky blue
    # 盾内层
    s2 = s * 0.78
    shield2 = [
        (cx, cy - s2 * 0.95),
        (cx + s2 * 0.85, cy - s2 * 0.55),
        (cx + s2 * 0.78, cy + s2 * 0.15),
        (cx, cy + s2 * 0.95),
        (cx - s2 * 0.78, cy + s2 * 0.15),
        (cx - s2 * 0.85, cy - s2 * 0.55),
    ]
    d.polygon(shield2, fill=(8, 47, 73, 255))

    # 中心上箭头（象征 Windows 更新）
    arrow_col = (186, 198, 214, 255)
    lw = max(4, size // 42)
    aw = size * 0.09
    tip = (cx, cy - size * 0.10)
    left = (cx - aw, cy + size * 0.01)
    right = (cx + aw, cy + size * 0.01)
    d.line([left, tip, right], fill=arrow_col, width=lw)
    d.line([(cx, cy - size * 0.04), (cx, cy + size * 0.11)], fill=arrow_col, width=lw)

    # 禁止环（拦截更新）
    r = size * 0.20
    width = max(7, size // 26)
    d.ellipse(
        [cx - r, cy - r, cx + r, cy + r],
        outline=(248, 113, 113, 255),
        width=width,
    )
    ang = math.radians(40)
    rr = r - width * 0.35
    x1 = cx + rr * math.cos(ang + math.pi)
    y1 = cy + rr * math.sin(ang + math.pi)
    x2 = cx + rr * math.cos(ang)
    y2 = cy + rr * math.sin(ang)
    d.line([(x1, y1), (x2, y2)], fill=(248, 113, 113, 255), width=width)

    return img


def save_all(out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    logo = create_logo(512)
    png_path = out_dir / "logo.png"
    logo.save(png_path, "PNG")

    # 多尺寸 ICO
    sizes = [16, 24, 32, 48, 64, 128, 256]
    icons = [create_logo(s) for s in sizes]
    ico_path = out_dir / "logo.ico"
    icons[-1].save(
        ico_path,
        format="ICO",
        sizes=[(s, s) for s in sizes],
        append_images=icons[:-1],
    )

    # 托盘用
    create_logo(64).save(out_dir / "tray.png", "PNG")
    print(f"Saved: {png_path}")
    print(f"Saved: {ico_path}")


if __name__ == "__main__":
    save_all(Path(__file__).resolve().parent / "assets")
