# -*- coding: utf-8 -*-
"""生成 凑数大师 Logo / ICO — 紫色主题，∑ + 目标靶心 + 组合点"""

from pathlib import Path

from PIL import Image, ImageDraw


def create_logo(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    margin = size // 32
    # 外圆深底
    d.ellipse(
        [margin, margin, size - margin, size - margin],
        fill=(15, 23, 42, 255),
    )
    # 内环
    m2 = size // 11
    d.ellipse(
        [m2, m2, size - m2, size - m2],
        fill=(30, 27, 75, 255),
    )

    cx, cy = size // 2, size // 2

    # 紫色光晕环
    ring = size // 7
    d.ellipse(
        [cx - ring * 2, cy - ring * 2, cx + ring * 2, cy + ring * 2],
        outline=(139, 92, 246, 255),
        width=max(3, size // 48),
    )
    d.ellipse(
        [cx - ring, cy - ring, cx + ring, cy + ring],
        outline=(167, 139, 250, 200),
        width=max(2, size // 64),
    )

    # 中心靶心
    r0 = size // 14
    d.ellipse([cx - r0, cy - r0, cx + r0, cy + r0], fill=(139, 92, 246, 255))
    r1 = size // 28
    d.ellipse([cx - r1, cy - r1, cx + r1, cy + r1], fill=(248, 250, 252, 255))

    # 环绕的数值点（组合感）
    dots = [
        (0.72, 0.32, (34, 197, 94, 255), 0.045),
        (0.78, 0.55, (56, 189, 248, 255), 0.038),
        (0.68, 0.72, (251, 191, 36, 255), 0.042),
        (0.28, 0.30, (244, 114, 182, 255), 0.036),
        (0.22, 0.58, (52, 211, 153, 255), 0.040),
        (0.32, 0.75, (96, 165, 250, 255), 0.034),
    ]
    for fx, fy, col, fr in dots:
        x, y = int(size * fx), int(size * fy)
        r = int(size * fr)
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)

    # 连接线（部分点连到中心）— 表示「凑合」
    line_col = (167, 139, 250, 160)
    lw = max(2, size // 90)
    for fx, fy, _, _ in dots[::2]:
        x, y = int(size * fx), int(size * fy)
        d.line([(x, y), (cx, cy)], fill=line_col, width=lw)

    # 顶部小标签「Σ」感 — 用几何画近似求和符号
    # 左上横 + 中斜 + 左下横
    sum_col = (248, 250, 252, 255)
    sw = max(3, size // 42)
    sx = size * 0.38
    sy = size * 0.38
    w = size * 0.24
    h = size * 0.26
    # 实际上中心已是靶心，在底部画小型「= 目标」条
    bar_w, bar_h = size * 0.36, size * 0.08
    bx = cx - bar_w / 2
    by = cy + size * 0.28
    d.rounded_rectangle(
        [bx, by, bx + bar_w, by + bar_h],
        radius=max(4, size // 40),
        fill=(76, 29, 149, 255),
    )
    # 条内三段小块 = 已凑齐
    gap = bar_w * 0.08
    seg_w = (bar_w - gap * 4) / 3
    for i in range(3):
        x0 = bx + gap + i * (seg_w + gap)
        d.rounded_rectangle(
            [x0, by + bar_h * 0.28, x0 + seg_w, by + bar_h * 0.72],
            radius=2,
            fill=(196, 181, 253, 255) if i < 2 else (34, 197, 94, 255),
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
