# -*- coding: utf-8 -*-
"""生成 文字批量替换工具 Logo / ICO"""

from pathlib import Path

from PIL import Image, ImageDraw


def create_logo(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    margin = size // 32
    # 外圆深蓝
    d.ellipse(
        [margin, margin, size - margin, size - margin],
        fill=(15, 23, 42, 255),
    )
    m2 = size // 10
    d.ellipse(
        [m2, m2, size - m2, size - m2],
        fill=(30, 41, 59, 255),
    )

    cx, cy = size // 2, size // 2

    # 文档卡片
    card_w = size * 0.42
    card_h = size * 0.50
    left = cx - card_w * 0.55
    top = cy - card_h * 0.48
    d.rounded_rectangle(
        [left, top, left + card_w, top + card_h],
        radius=max(8, size // 24),
        fill=(51, 65, 85, 255),
    )
    # 折角
    fold = size * 0.09
    d.polygon(
        [
            (left + card_w - fold, top),
            (left + card_w, top + fold),
            (left + card_w - fold, top + fold),
        ],
        fill=(71, 85, 105, 255),
    )

    # 旧文字横线（被划掉感）
    old_col = (148, 163, 184, 255)
    y1 = top + card_h * 0.32
    d.rounded_rectangle(
        [left + card_w * 0.14, y1, left + card_w * 0.78, y1 + size * 0.04],
        radius=3,
        fill=old_col,
    )
    # 删除线
    d.line(
        [
            (left + card_w * 0.12, y1 + size * 0.02),
            (left + card_w * 0.80, y1 + size * 0.02),
        ],
        fill=(239, 68, 68, 220),
        width=max(3, size // 64),
    )

    # 新文字横线（高亮）
    y2 = top + card_h * 0.55
    d.rounded_rectangle(
        [left + card_w * 0.14, y2, left + card_w * 0.72, y2 + size * 0.045],
        radius=3,
        fill=(14, 165, 233, 255),
    )
    y3 = top + card_h * 0.70
    d.rounded_rectangle(
        [left + card_w * 0.14, y3, left + card_w * 0.55, y3 + size * 0.035],
        radius=3,
        fill=(56, 189, 248, 200),
    )

    # 右侧替换箭头圆
    r = size * 0.16
    ax = cx + size * 0.22
    ay = cy + size * 0.02
    d.ellipse(
        [ax - r, ay - r, ax + r, ay + r],
        fill=(14, 165, 233, 255),
    )
    # 双向替换箭头简化：→ 与 小竖条
    aw = max(4, size // 40)
    d.line(
        [(ax - r * 0.45, ay), (ax + r * 0.35, ay)],
        fill=(255, 255, 255, 255),
        width=aw,
    )
    d.polygon(
        [
            (ax + r * 0.50, ay),
            (ax + r * 0.18, ay - r * 0.28),
            (ax + r * 0.18, ay + r * 0.28),
        ],
        fill=(255, 255, 255, 255),
    )
    # 下方小回箭头
    d.arc(
        [ax - r * 0.55, ay - r * 0.15, ax + r * 0.25, ay + r * 0.55],
        start=20,
        end=200,
        fill=(224, 242, 254, 255),
        width=max(3, size // 70),
    )

    # 顶部「Aa」感标签
    tag_w, tag_h = size * 0.22, size * 0.10
    tx = cx - tag_w / 2
    ty = cy - size * 0.40
    d.rounded_rectangle(
        [tx, ty, tx + tag_w, ty + tag_h],
        radius=max(4, size // 36),
        fill=(34, 197, 94, 255),
    )

    return img


def save_all(out_dir: Path):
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
