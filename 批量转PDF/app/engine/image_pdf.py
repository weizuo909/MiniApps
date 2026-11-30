from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

from .models import choose_image_orientation, page_points

_RENDER_DPI = 144


def images_to_pdf(
    sources: list[Path],
    dest: Path,
    *,
    paper: str,
    orientation_mode: str,
    margin_cm: float,
) -> int:
    pages: list[Image.Image] = []
    for source in sources:
        pages.extend(_pages_for_image(source, paper, orientation_mode, margin_cm))
    if not pages:
        raise RuntimeError("图片里没有可转换的画面。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    first, rest = pages[0], pages[1:]
    first.save(dest, "PDF", resolution=_RENDER_DPI, save_all=True, append_images=rest)
    for page in pages:
        page.close()
    return len(pages)


def _pages_for_image(source: Path, paper: str, orientation_mode: str, margin_cm: float) -> list[Image.Image]:
    frames: list[Image.Image] = []
    with Image.open(source) as image:
        image_format = (image.format or "").upper()
        if image_format == "GIF":
            frames.append(_to_rgb(image))
        else:
            index = 0
            while True:
                try:
                    image.seek(index)
                except EOFError:
                    break
                frames.append(_to_rgb(image))
                index += 1
                if index > 200:
                    break
    if not frames:
        raise RuntimeError(f"无法读取图片：{source.name}")
    rendered: list[Image.Image] = []
    for frame in frames:
        orientation = choose_image_orientation(orientation_mode, frame.width, frame.height)
        rendered.append(_place_on_page(frame, paper, orientation, margin_cm))
        frame.close()
    return rendered


def _to_rgb(image: Image.Image) -> Image.Image:
    converted = ImageOps.exif_transpose(image)
    if converted.mode == "RGBA":
        background = Image.new("RGB", converted.size, "white")
        background.paste(converted, mask=converted.getchannel("A"))
        return background
    if converted.mode == "RGB":
        return converted.copy()
    return converted.convert("RGB")


def _place_on_page(image: Image.Image, paper: str, orientation: str, margin_cm: float) -> Image.Image:
    width_pt, height_pt = page_points(paper, orientation)
    page_w = max(1, round(width_pt * _RENDER_DPI / 72))
    page_h = max(1, round(height_pt * _RENDER_DPI / 72))
    margin = max(0, round(margin_cm / 2.54 * _RENDER_DPI))
    box_w = max(1, page_w - margin * 2)
    box_h = max(1, page_h - margin * 2)
    scale = min(box_w / image.width, box_h / image.height, 1)
    draw_w = max(1, round(image.width * scale))
    draw_h = max(1, round(image.height * scale))
    if (draw_w, draw_h) != image.size:
        resized = image.resize((draw_w, draw_h), Image.Resampling.LANCZOS)
    else:
        resized = image
    canvas = Image.new("RGB", (page_w, page_h), "white")
    left = margin + (box_w - draw_w) // 2
    top = margin + (box_h - draw_h) // 2
    canvas.paste(resized, (left, top))
    if resized is not image:
        resized.close()
    return canvas
