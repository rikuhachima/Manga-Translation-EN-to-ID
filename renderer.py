"""Connected-component manga text eraser and supersampled comic typesetter."""

from __future__ import annotations

import os
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

DEFAULT_FONT_CANDIDATES = [
    "/system/fonts/ComingSoon.ttf",
    "/usr/share/fonts/truetype/comic/ComingSoon.ttf",
    "/system/fonts/DroidSans-Bold.ttf",
    "/system/fonts/Roboto-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def resolve_font(font_path: Optional[str] = None) -> str:
    if font_path and os.path.exists(font_path):
        return font_path
    for cand in DEFAULT_FONT_CANDIDATES:
        if os.path.exists(cand):
            return cand
    raise FileNotFoundError(
        "Tidak ditemukan font .ttf yang valid. Gunakan opsi --font <path/to/font.ttf>."
    )


def luminance(rgb: Tuple[int, int, int]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def _clamp_box(box: List[int], img_w: int, img_h: int) -> Tuple[int, int, int, int]:
    x1, y1, x2, y2 = box
    x1 = max(0, min(img_w - 1, int(x1)))
    y1 = max(0, min(img_h - 1, int(y1)))
    x2 = max(x1 + 1, min(img_w, int(x2)))
    y2 = max(y1 + 1, min(img_h, int(y2)))
    return x1, y1, x2, y2


def estimate_border_whiteness(img: Image.Image, box: Tuple[int, int, int, int]) -> float:
    """Measure fraction of near-white pixels on the outer perimeter of a box."""
    x1, y1, x2, y2 = box
    px = img.load()
    total = 0
    white = 0
    for x in range(x1, x2):
        for y in (y1, y2 - 1):
            total += 1
            if luminance(px[x, y]) >= 230:
                white += 1
    for y in range(y1, y2):
        for x in (x1, x2 - 1):
            total += 1
            if luminance(px[x, y]) >= 230:
                white += 1
    return white / total if total else 1.0


def erase_text_in_box(
    img: Image.Image,
    box: Tuple[int, int, int, int],
    lum_thresh: int = 228,
    max_comp_w: int = 260,
    max_comp_h: int = 90,
    dilate_px: int = 1,
    fill_color: Tuple[int, int, int] = (255, 255, 255),
) -> int:
    """Erase dark letter islands strictly inside box without touching borders."""
    x1, y1, x2, y2 = _clamp_box(list(box), img.width, img.height)
    w = x2 - x1
    h = y2 - y1
    if w <= 2 or h <= 2:
        return 0
    px = img.load()

    dark = [[False] * w for _ in range(h)]
    for yy in range(h):
        for xx in range(w):
            if luminance(px[x1 + xx, y1 + yy]) < lum_thresh:
                dark[yy][xx] = True

    visited = [[False] * w for _ in range(h)]
    to_erase = set()

    for sy in range(h):
        for sx in range(w):
            if not dark[sy][sx] or visited[sy][sx]:
                continue
            q = deque([(sx, sy)])
            visited[sy][sx] = True
            comp = []
            touches_edge = False
            minx = maxx = sx
            miny = maxy = sy
            while q:
                cx, cy = q.popleft()
                comp.append((cx, cy))
                if cx == 0 or cy == 0 or cx == w - 1 or cy == h - 1:
                    touches_edge = True
                if cx < minx:
                    minx = cx
                if cx > maxx:
                    maxx = cx
                if cy < miny:
                    miny = cy
                if cy > maxy:
                    maxy = cy
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = cx + dx, cy + dy
                        if (
                            0 <= nx < w
                            and 0 <= ny < h
                            and dark[ny][nx]
                            and not visited[ny][nx]
                        ):
                            visited[ny][nx] = True
                            q.append((nx, ny))
            cw = maxx - minx + 1
            ch = maxy - miny + 1
            if touches_edge or cw > max_comp_w or ch > max_comp_h:
                continue
            for p in comp:
                to_erase.add(p)

    expanded = set(to_erase)
    if dilate_px > 0:
        for cx, cy in to_erase:
            for dy in range(-dilate_px, dilate_px + 1):
                for dx in range(-dilate_px, dilate_px + 1):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < w and 0 <= ny < h:
                        if luminance(px[x1 + nx, y1 + ny]) < 248:
                            expanded.add((nx, ny))

    for cx, cy in expanded:
        px[x1 + cx, y1 + cy] = fill_color

    return len(expanded)


def boost_alpha_gamma(img_rgba: Image.Image, gamma: float = 0.78) -> Image.Image:
    r, g, b, a = img_rgba.split()
    lut = [min(255, int(255 * ((i / 255.0) ** gamma))) for i in range(256)]
    return Image.merge("RGBA", (r, g, b, a.point(lut)))


def wrap_text_to_width(
    text: str, font: ImageFont.FreeTypeFont, draw: ImageDraw.ImageDraw, max_w: int
) -> List[str]:
    """Wrap words to fit max_w, preserving explicit newlines."""
    paragraphs = text.split("\n")
    out_lines: List[str] = []
    for para in paragraphs:
        words = para.split()
        if not words:
            continue
        cur = words[0]
        for w in words[1:]:
            test = f"{cur} {w}"
            bbox = draw.textbbox((0, 0), test, font=font)
            if (bbox[2] - bbox[0]) <= max_w:
                cur = test
            else:
                out_lines.append(cur)
                cur = w
        out_lines.append(cur)
    return out_lines or [text]


def fit_text_lines(
    text: str,
    target_w: int,
    target_h: int,
    font_path: str,
    max_font: int = 28,
    min_font: int = 11,
    line_spacing: float = 1.16,
    forced_font_size: Optional[int] = None,
) -> Tuple[List[str], int]:
    """Choose the largest readable font size whose wrapped lines fit inside target_w x target_h."""
    tmp = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)

    if forced_font_size is not None:
        font = ImageFont.truetype(font_path, forced_font_size)
        lines = wrap_text_to_width(text, font, td, max(24, target_w))
        return lines, forced_font_size

    # Slight elliptical-bubble conservatism avoids hitting rounded corners
    safe_w = max(24, int(target_w * 0.96))
    safe_h = max(20, int(target_h * 0.96))

    for fs in range(max_font, min_font - 1, -1):
        font = ImageFont.truetype(font_path, fs)
        lines = wrap_text_to_width(text, font, td, safe_w)
        bboxes = [td.textbbox((0, 0), ln, font=font) for ln in lines]
        max_lw = max((b[2] - b[0] for b in bboxes), default=0)
        max_lh = max((b[3] - b[1] for b in bboxes), default=fs)
        total_h = int(fs * line_spacing) * (len(lines) - 1) + max_lh
        if max_lw <= safe_w and total_h <= safe_h:
            return lines, fs

    font = ImageFont.truetype(font_path, min_font)
    return wrap_text_to_width(text, font, td, safe_w), min_font


def draw_comic_text(
    img: Image.Image,
    center: Tuple[int, int],
    lines: List[str],
    font_path: str,
    font_size: int,
    line_spacing: float = 1.16,
    white_halo: bool = False,
    gamma: float = 0.78,
) -> None:
    scale = 2
    font = ImageFont.truetype(font_path, font_size * scale)
    tmp = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)

    bboxes = [td.textbbox((0, 0), ln, font=font) for ln in lines]
    line_widths = [b[2] - b[0] for b in bboxes]
    line_heights = [b[3] - b[1] for b in bboxes]
    step_y = int(font_size * scale * line_spacing)
    total_h = step_y * (len(lines) - 1) + max(line_heights, default=font_size * scale)
    max_w = max(line_widths, default=font_size * scale)

    pad = 16 * scale
    cw = max_w + pad * 2
    ch = total_h + pad * 2

    text_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ld = ImageDraw.Draw(text_layer)

    cur_y = pad
    for ln, b, lw in zip(lines, bboxes, line_widths):
        x = (cw - lw) // 2 - b[0]
        y = cur_y - b[1]
        ld.text((x, y), ln, font=font, fill=(0, 0, 0, 255))
        cur_y += step_y

    text_1x = boost_alpha_gamma(
        text_layer.resize((cw // scale, ch // scale), Image.Resampling.LANCZOS),
        gamma=0.84 if white_halo else gamma,
    )

    paste_x = int(center[0] - text_1x.width / 2)
    paste_y = int(center[1] - text_1x.height / 2)
    # Keep text inside image bounds
    paste_x = max(0, min(img.width - text_1x.width, paste_x))
    paste_y = max(0, min(img.height - text_1x.height, paste_y))

    if white_halo:
        halo_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        hd = ImageDraw.Draw(halo_layer)
        cur_y = pad
        for ln, b, lw in zip(lines, bboxes, line_widths):
            x = (cw - lw) // 2 - b[0]
            y = cur_y - b[1]
            hd.text(
                (x, y),
                ln,
                font=font,
                fill=(255, 255, 255, 255),
                stroke_width=4 * scale,
                stroke_fill=(255, 255, 255, 255),
            )
            cur_y += step_y
        halo_1x = halo_layer.resize((cw // scale, ch // scale), Image.Resampling.LANCZOS)
        img.paste(halo_1x, (paste_x, paste_y), halo_1x)

    img.paste(text_1x, (paste_x, paste_y), text_1x)


def render_page(
    src_path: Path,
    bubbles: List[Dict],
    out_path: Path,
    font_path: Optional[str] = None,
    debug_path: Optional[Path] = None,
    quality: int = 92,
) -> Path:
    """Erase English text and render Indonesian text for all active bubbles."""
    resolved_font = resolve_font(font_path)
    img = Image.open(src_path).convert("RGB")
    debug_img = img.copy() if debug_path else None
    ddraw = ImageDraw.Draw(debug_img) if debug_img else None

    for b in bubbles:
        if b.get("skip", False):
            continue
        text_id = str(b.get("text_id", "")).strip()
        if not text_id:
            continue

        erase_box = _clamp_box(b["erase_box"], img.width, img.height)
        white_halo = b.get("white_halo")
        if white_halo is None:
            white_halo = estimate_border_whiteness(img, erase_box) < 0.72

        erase_text_in_box(
            img,
            erase_box,
            lum_thresh=int(b.get("lum_thresh", 225 if white_halo else 230)),
            max_comp_w=int(b.get("max_comp_w", max(120, erase_box[2] - erase_box[0]))),
            max_comp_h=int(b.get("max_comp_h", 90 if not white_halo else 45)),
            dilate_px=int(b.get("dilate_px", 1)),
        )

        if ddraw is not None:
            ddraw.rectangle(erase_box, outline=(0, 180, 255), width=2)
            label = f"#{b.get('id', '?')}"
            ddraw.text((erase_box[0] + 2, max(0, erase_box[1] - 14)), label, fill=(255, 40, 40))

    # Draw text in second pass so overlapping erase boxes never clip rendered text
    for b in bubbles:
        if b.get("skip", False):
            continue
        text_id = str(b.get("text_id", "")).strip()
        if not text_id:
            continue

        tbox = _clamp_box(b.get("text_box", b["erase_box"]), img.width, img.height)
        cx = int(b.get("center", [(tbox[0] + tbox[2]) // 2, (tbox[1] + tbox[3]) // 2])[0])
        cy = int(b.get("center", [(tbox[0] + tbox[2]) // 2, (tbox[1] + tbox[3]) // 2])[1])
        target_w = max(32, tbox[2] - tbox[0])
        target_h = max(24, tbox[3] - tbox[1])

        white_halo = b.get("white_halo")
        if white_halo is None:
            white_halo = estimate_border_whiteness(img, _clamp_box(b["erase_box"], img.width, img.height)) < 0.72

        forced_fs = b.get("font_size")
        if forced_fs is not None:
            forced_fs = int(forced_fs)
        max_fs = max(
            18,
            min(38, int(min(target_h * 0.42, max(img.width, img.height) * 0.032))),
        )
        lines, fs = fit_text_lines(
            text_id,
            target_w=target_w,
            target_h=target_h,
            font_path=resolved_font,
            max_font=max_fs,
            min_font=11,
            line_spacing=float(b.get("line_spacing", 1.16)),
            forced_font_size=forced_fs,
        )
        draw_comic_text(
            img,
            center=(cx, cy),
            lines=lines,
            font_path=resolved_font,
            font_size=fs,
            line_spacing=float(b.get("line_spacing", 1.16)),
            white_halo=bool(white_halo),
            gamma=0.85,
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    ext = out_path.suffix.lower()
    if ext == ".webp":
        img.save(out_path, "WEBP", quality=quality, method=6)
    elif ext in (".jpg", ".jpeg"):
        img.save(out_path, "JPEG", quality=quality, optimize=True)
    else:
        img.save(out_path)

    if debug_img and debug_path:
        debug_path.parent.mkdir(parents=True, exist_ok=True)
        debug_img.save(debug_path)

    return out_path
