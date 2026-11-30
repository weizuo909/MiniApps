# -*- coding: utf-8 -*-
"""生成 批量重命名工具 Logo / ICO"""

from pathlib import Path

from PIL import Image, ImageDraw


def create_logo(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    margin = size // 32
    # 外圆
    d.ellipse(
        [margin, margin, size - margin, size - margin],
        fill=(15, 23, 42, 255),
    )
    # 内圆
    m2 = size // 10
    d.ellipse(
        [m2, m2, size - m2, size - m2],
        fill=(30, 41, 59, 255),
    )

    cx, cy = size // 2, size // 2

    # 左侧文件卡片
    card_w = size * 0.28
    card_h = size * 0.36
    left_x = cx - size * 0.28
    top_y = cy - card_h * 0.45
    d.rounded_rectangle(
        [left_x, top_y, left_x + card_w, top_y + card_h],
        radius=max(6, size // 28),
        fill=(51, 65, 85, 255),
    )
    # 文件折角
    fold = size * 0.08
    d.polygon(
        [
            (left_x + card_w - fold, top_y),
            (left_x + card_w, top_y + fold),
            (left_x + card_w - fold, top_y + fold),
        ],
        fill=(71, 85, 105, 255),
    )
    # 文件内横线（旧名感）
    line_col = (148, 163, 184, 255)
    for i in range(3):
        y = top_y + card_h * 0.38 + i * (size * 0.055)
        d.rounded_rectangle(
            [left_x + card_w * 0.18, y, left_x + card_w * 0.72, y + size * 0.028],
            radius=2,
            fill=line_col,
        )

    # 箭头
    arrow_col = (14, 165, 233, 255)
    aw = max(4, size // 36)
    ax1 = cx - size * 0.04
    ax2 = cx + size * 0.06
    ay = cy + size * 0.02
    d.line([(ax1, ay), (ax2, ay)], fill=arrow_col, width=aw)
    d.polygon(
        [
            (ax2 + size * 0.02, ay),
            (ax2 - size * 0.03, ay - size * 0.05),
            (ax2 - size * 0.03, ay + size * 0.05),
        ],
        fill=arrow_col,
    )

    # 右侧编号卡片
    right_x = cx + size * 0.02
    d.rounded_rectangle(
        [right_x, top_y, right_x + card_w, top_y + card_h],
        radius=max(6, size // 28),
        fill=(14, 165, 233, 255),
    )
    # 序号感：三个小方块数字条
    badge_col = (224, 242, 254, 255)
    for i, label_w in enumerate([0.55, 0.65, 0.48]):
        y = top_y + card_h * 0.28 + i * (size * 0.075)
        d.rounded_rectangle(
            [
                right_x + card_w * 0.18,
                y,
                right_x + card_w * (0.18 + label_w),
                y + size * 0.045,
            ],
            radius=3,
            fill=badge_col if i != 1 else (8, 47, 73, 255),
        )

    # 顶部小标签 #01
    tag_w, tag_h = size * 0.18, size * 0.09
    tx = cx - tag_w / 2
    ty = cy - size * 0.38
    d.rounded_rectangle(
        [tx, ty, tx + tag_w, ty + tag_h],
        radius=max(4, size // 40),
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
