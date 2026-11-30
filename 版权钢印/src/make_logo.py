# -*- coding: utf-8 -*-
"""生成 版权钢印 Logo / ICO — 印章 + 水印斜纹"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _font(size: int) -> ImageFont.ImageFont:
    for p in (
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
    ):
        try:
            return ImageFont.truetype(p, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def create_logo(size: int = 512) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    margin = size // 28
    # 深色圆底
    d.ellipse(
        [margin, margin, size - margin, size - margin],
        fill=(15, 23, 42, 255),
    )
    # 内圈琥珀环（印章感）
    m2 = size // 9
    d.ellipse(
        [m2, m2, size - m2, size - m2],
        outline=(245, 158, 11, 255),
        width=max(4, size // 36),
    )
    m3 = size // 6
    d.ellipse(
        [m3, m3, size - m3, size - m3],
        outline=(251, 191, 36, 180),
        width=max(2, size // 64),
    )

    # 斜向水印细线
    for i in range(-4, 8):
        x0 = i * size // 5
        d.line(
            [(x0, 0), (x0 + size, size)],
            fill=(148, 163, 184, 50),
            width=max(1, size // 128),
        )

    # 中心「印」字
    font = _font(size // 3)
    text = "印"
    try:
        bbox = d.textbbox((0, 0), text, font=font)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    except Exception:
        tw, th = size // 3, size // 3
    d.text(
        ((size - tw) / 2, (size - th) / 2 - size // 40),
        text,
        font=font,
        fill=(251, 191, 36, 255),
    )

    # 底部小字
    font2 = _font(max(18, size // 16))
    sub = "STAMP"
    try:
        bbox = d.textbbox((0, 0), sub, font=font2)
        tw2 = bbox[2] - bbox[0]
    except Exception:
        tw2 = size // 4
    d.text(
        ((size - tw2) / 2, size * 0.72),
        sub,
        font=font2,
        fill=(148, 163, 184, 220),
    )

    return img


def main() -> None:
    assets = Path(__file__).resolve().parent / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    logo = create_logo(512)
    png = assets / "logo.png"
    ico = assets / "logo.ico"
    logo.save(png)
    # multi-size ico
    sizes = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    icons = [logo.resize(s, Image.Resampling.LANCZOS) for s in sizes]
    icons[0].save(ico, format="ICO", sizes=sizes)
    print("OK", png, ico)


if __name__ == "__main__":
    main()
