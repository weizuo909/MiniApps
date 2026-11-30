"""Generate SubTracker Windows icons from the source logo."""
from __future__ import annotations

import struct
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

AI_SRC = ASSETS / "logo-source.png"

BG = (17, 17, 19, 255)
RIM = (124, 110, 240, 255)
BELL = (139, 124, 245, 255)
BELL_HI = (196, 186, 255, 255)
BELL_DK = (104, 90, 220, 255)
DOT = (242, 128, 92, 255)
DOT_HI = (255, 176, 148, 255)


def rounded_mask(size: int, radius: int, padding: int = 0) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle(
        (padding, padding, size - 1 - padding, size - 1 - padding),
        radius=radius,
        fill=255,
    )
    return mask


def draw_bell(draw: ImageDraw.ImageDraw, cx: float, cy: float, s: float) -> None:
    # Handle
    draw.rounded_rectangle(
        (cx - 38 * s, cy - 228 * s, cx + 38 * s, cy - 132 * s),
        radius=max(8, int(26 * s)),
        fill=BELL,
    )
    # Dome + body
    draw.pieslice(
        (cx - 168 * s, cy - 188 * s, cx + 168 * s, cy + 120 * s),
        180,
        360,
        fill=BELL,
    )
    draw.rectangle(
        (cx - 168 * s, cy - 40 * s, cx + 168 * s, cy + 86 * s),
        fill=BELL,
    )
    # Flare
    draw.ellipse(
        (cx - 198 * s, cy + 28 * s, cx + 198 * s, cy + 148 * s),
        fill=BELL,
    )
    # Inner shade under flare to keep a clean lip
    draw.ellipse(
        (cx - 150 * s, cy + 18 * s, cx + 150 * s, cy + 92 * s),
        fill=BELL_DK,
    )
    draw.ellipse(
        (cx - 150 * s, cy + 6 * s, cx + 150 * s, cy + 80 * s),
        fill=BELL,
    )
    # Clapper
    draw.ellipse(
        (cx - 58 * s, cy + 126 * s, cx + 58 * s, cy + 214 * s),
        fill=BELL_DK,
    )
    draw.ellipse(
        (cx - 52 * s, cy + 118 * s, cx + 52 * s, cy + 206 * s),
        fill=BELL,
    )
    # Highlight
    draw.arc(
        (cx - 110 * s, cy - 150 * s, cx + 90 * s, cy + 70 * s),
        200,
        310,
        fill=BELL_HI,
        width=max(6, int(22 * s)),
    )
    # Notification dot
    draw.ellipse(
        (cx + 86 * s, cy - 146 * s, cx + 186 * s, cy - 46 * s),
        fill=DOT,
    )
    draw.ellipse(
        (cx + 108 * s, cy - 132 * s, cx + 148 * s, cy - 92 * s),
        fill=DOT_HI,
    )


def render_drawn(size: int) -> Image.Image:
    src = 1024
    img = Image.new("RGBA", (src, src), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    pad = 36
    radius = 220
    draw.rounded_rectangle((pad, pad, src - pad - 1, src - pad - 1), radius=radius, fill=RIM)
    inner = pad + 28
    draw.rounded_rectangle(
        (inner, inner, src - inner - 1, src - inner - 1),
        radius=radius - 24,
        fill=BG,
    )
    draw_bell(draw, 512, 548, 1.05)
    if size != src:
        img = img.resize((size, size), Image.Resampling.LANCZOS)
    return img


def clean_ai_logo() -> Image.Image | None:
    if not AI_SRC.exists():
        return None
    src = Image.open(AI_SRC).convert("RGBA")
    w, h = src.size
    pix = src.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = pix[x, y]
            if r >= 228 and g >= 228 and b >= 228:
                pix[x, y] = (0, 0, 0, 0)

    # Repaint the rounded rim so the corner watermark is gone.
    pad = max(2, w // 90)
    rim_w = max(10, int(w * 0.046))
    radius = int(w * 0.22)
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle((pad, pad, w - 1 - pad, h - 1 - pad), radius=radius, fill=RIM)
    inner = pad + rim_w
    draw.rounded_rectangle(
        (inner, inner, w - 1 - inner, h - 1 - inner),
        radius=max(8, radius - rim_w),
        fill=(0, 0, 0, 0),
    )
    src = Image.alpha_composite(src, overlay)

    mask = rounded_mask(w, radius, padding=pad)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.paste(src, mask=mask)
    return out


def save_ico(path: Path, images: list[Image.Image]) -> None:
    pngs: list[bytes] = []
    for im in images:
        buf = BytesIO()
        im.save(buf, format="PNG")
        pngs.append(buf.getvalue())

    count = len(images)
    offset = 6 + 16 * count
    header = struct.pack("<HHH", 0, 1, count)
    entries = b""
    payload = b""
    for im, png in zip(images, pngs):
        w, h = im.size
        bw = 0 if w >= 256 else w
        bh = 0 if h >= 256 else h
        entries += struct.pack("<BBBBHHII", bw, bh, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
        payload += png
    path.write_bytes(header + entries + payload)


def fit_square(img: Image.Image, size: int) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fitted = img.copy()
    fitted.thumbnail((size, size), Image.Resampling.LANCZOS)
    x = (size - fitted.width) // 2
    y = (size - fitted.height) // 2
    canvas.paste(fitted, (x, y), fitted)
    return canvas


def main() -> None:
    ai = clean_ai_logo()
    large = fit_square(ai, 1024) if ai is not None else render_drawn(1024)
    large = large.filter(ImageFilter.UnsharpMask(radius=1.2, percent=80, threshold=2))

    png_1024 = ASSETS / "icon.png"
    large.save(png_1024)

    logo = fit_square(large, 256)
    logo.save(ASSETS / "logo.png")

    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    ico_images = []
    for s in sizes:
        frame = fit_square(large, s)
        ico_images.append(frame)
        if s == 32:
            frame.save(ASSETS / "tray.png")

    save_ico(ASSETS / "icon.ico", ico_images)
    print("Wrote", ASSETS)


if __name__ == "__main__":
    main()
