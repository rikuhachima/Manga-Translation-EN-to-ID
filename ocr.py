"""Local Tesseract OCR + hybrid manga speech-bubble detection (zero AI tokens)."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageOps


def is_tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def _lum(rgb: Tuple[int, int, int]) -> float:
    return 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]


def _clean_word(text: str) -> str:
    return text.strip().replace("\r", "").replace("\n", "")


def _is_valid_token(text: str, conf: float, min_conf: float) -> bool:
    if not text:
        return False
    # Allow crisp punctuation tokens inside valid speech bubbles
    if conf < min_conf:
        return False
    alnum = sum(1 for c in text if c.isalnum())
    if alnum == 0:
        return False
    # Reject single stray non-word symbols that Tesseract reads off lineart
    if len(text) == 1 and text.upper() not in ("I", "A"):
        return False
    if alnum / max(1, len(text)) < 0.45:
        return False
    return True


def _run_tesseract_tsv(
    img: Image.Image,
    psm: int = 11,
    lang: str = "eng",
    tessdata: Optional[str] = None,
) -> List[Dict]:
    """Run Tesseract CLI and return parsed word boxes."""
    if not is_tesseract_available():
        raise RuntimeError(
            "Tesseract belum terpasang. Jalankan: pkg update && pkg install tesseract "
            "(atau gunakan --ocr ocrspace)."
        )
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        img.save(tmp_path, "PNG")
        cmd = [
            "tesseract",
            tmp_path,
            "stdout",
            "-l",
            lang,
            "--psm",
            str(psm),
            "--oem",
            "1",
        ]
        if tessdata:
            cmd.extend(["--tessdata-dir", tessdata])
        cmd.append("tsv")
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Tesseract gagal (code {proc.returncode}): {proc.stderr.strip()}"
            )
        words: List[Dict] = []
        reader = csv.DictReader(io.StringIO(proc.stdout), delimiter="\t")
        for row in reader:
            try:
                level = int(row.get("level", "0"))
                if level != 5:
                    continue
                conf = float(row.get("conf", "-1"))
                text = _clean_word(row.get("text", ""))
                x = int(row.get("left", "0"))
                y = int(row.get("top", "0"))
                w = int(row.get("width", "0"))
                h = int(row.get("height", "0"))
                if w <= 0 or h <= 0 or not text:
                    continue
                words.append(
                    {
                        "text": text,
                        "conf": conf,
                        "x1": x,
                        "y1": y,
                        "x2": x + w,
                        "y2": y + h,
                        "block": int(row.get("block_num", "0")),
                        "par": int(row.get("par_num", "0")),
                        "line": int(row.get("line_num", "0")),
                    }
                )
            except Exception:
                continue
        return words
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


def _prepare_for_ocr(img: Image.Image, target_min_w: int = 2000) -> Tuple[Image.Image, float]:
    gray = ImageOps.grayscale(img)
    # Slight autocontrast keeps thin handwritten comic letters sharp
    gray = ImageOps.autocontrast(gray, cutoff=0.5)
    scale = 1.0
    if img.width < target_min_w:
        scale = min(2.0, target_min_w / max(1, img.width))
        new_size = (int(img.width * scale), int(img.height * scale))
        gray = gray.resize(new_size, Image.Resampling.LANCZOS)
    return gray, scale


def _white_surround_ratio(img: Image.Image, box: Tuple[int, int, int, int], pad: int = 5) -> float:
    x1, y1, x2, y2 = box
    px = img.load()
    ax1 = max(0, x1 - pad)
    ay1 = max(0, y1 - pad)
    ax2 = min(img.width, x2 + pad)
    ay2 = min(img.height, y2 + pad)
    total = 0
    white = 0
    for y in range(ay1, ay2):
        for x in range(ax1, ax2):
            if x1 <= x < x2 and y1 <= y < y2:
                continue
            total += 1
            if _lum(px[x, y]) >= 230:
                white += 1
    return white / total if total else 1.0


def _group_words_into_lines(words: List[Dict]) -> List[Dict]:
    if not words:
        return []
    ordered = sorted(words, key=lambda w: ((w["y1"] + w["y2"]) / 2, w["x1"]))
    lines: List[List[Dict]] = []
    for w in ordered:
        wyc = (w["y1"] + w["y2"]) / 2
        wh = w["y2"] - w["y1"]
        placed = False
        for line in lines:
            lyc = sum((x["y1"] + x["y2"]) / 2 for x in line) / len(line)
            lh = sum((x["y2"] - x["y1"]) for x in line) / len(line)
            if abs(wyc - lyc) <= max(wh, lh) * 0.58:
                # Tighter horizontal gap prevents merging adjacent bubbles on the same row
                min_gap = min(
                    max(0, w["x1"] - x["x2"], x["x1"] - w["x2"]) for x in line
                )
                if min_gap <= max(wh, lh) * 1.25:
                    line.append(w)
                    placed = True
                    break
        if not placed:
            lines.append([w])

    line_objs: List[Dict] = []
    for line in lines:
        line.sort(key=lambda w: w["x1"])
        x1 = min(w["x1"] for w in line)
        y1 = min(w["y1"] for w in line)
        x2 = max(w["x2"] for w in line)
        y2 = max(w["y2"] for w in line)
        line_objs.append(
            {
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "h": max(1, y2 - y1),
                "text": " ".join(w["text"] for w in line),
                "conf": sum(w["conf"] for w in line) / len(line),
                "words": line,
            }
        )
    return line_objs


def _has_dark_divider_between(img: Image.Image, a: Dict, b: Dict) -> bool:
    """Detect if a horizontal black bubble border crosses the vertical gap between line a and line b."""
    top, bot = (a, b) if a["y1"] <= b["y1"] else (b, a)
    ox1 = max(top["x1"], bot["x1"])
    ox2 = min(top["x2"], bot["x2"])
    if ox2 - ox1 < 8 or bot["y1"] <= top["y2"]:
        return False
    px = img.load()
    xs = list(range(ox1, ox2, max(1, (ox2 - ox1) // 10)))
    for y in range(top["y2"], bot["y1"]):
        dark_hits = sum(1 for x in xs if _lum(px[x, y]) < 155)
        if dark_hits >= max(3, int(len(xs) * 0.65)):
            return True
    return False


def _cluster_lines_into_bubbles(img: Image.Image, lines: List[Dict]) -> List[Dict]:
    if not lines:
        return []
    n = len(lines)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[ri] = rj

    for i in range(n):
        for j in range(i + 1, n):
            a, b = lines[i], lines[j]
            avg_h = (a["h"] + b["h"]) / 2
            vgap = max(0, b["y1"] - a["y2"], a["y1"] - b["y2"])
            if vgap > avg_h * 0.98:
                continue
            acx = (a["x1"] + a["x2"]) / 2
            bcx = (b["x1"] + b["x2"]) / 2
            overlap = min(a["x2"], b["x2"]) - max(a["x1"], b["x1"])
            min_w = min(a["x2"] - a["x1"], b["x2"] - b["x1"])
            if overlap <= -avg_h * 0.4 and abs(acx - bcx) > max(min_w * 0.65, avg_h * 1.4):
                continue
            if _has_dark_divider_between(img, a, b):
                continue
            union(i, j)

    groups: Dict[int, List[Dict]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(lines[i])

    bubbles: List[Dict] = []
    for grp in groups.values():
        grp.sort(key=lambda ln: ln["y1"])
        x1 = min(ln["x1"] for ln in grp)
        y1 = min(ln["y1"] for ln in grp)
        x2 = max(ln["x2"] for ln in grp)
        y2 = max(ln["y2"] for ln in grp)
        text = " ".join(ln["text"] for ln in grp)
        text = re.sub(r"([A-Za-z])-\s+([A-Za-z])", r"\1\2", text)
        text = re.sub(r"\s+", " ", text).strip()
        if sum(1 for c in text if c.isalpha()) < 2:
            continue
        pad_x = max(8, int((x2 - x1) * 0.08))
        pad_y = max(8, int((y2 - y1) * 0.08))
        ebox = [
            max(0, x1 - pad_x),
            max(0, y1 - pad_y),
            min(img.width, x2 + pad_x),
            min(img.height, y2 + pad_y),
        ]
        bubbles.append(
            {
                "text_en": text,
                "text_id": "",
                "conf": round(sum(ln["conf"] for ln in grp) / len(grp), 1),
                "erase_box": ebox,
                "text_box": [x1, y1, x2, y2],
                "center": [(x1 + x2) // 2, (y1 + y2) // 2],
                "white_halo": None,
                "font_size": None,
                "skip": False,
            }
        )
    return bubbles


def _sort_reading_order(bubbles: List[Dict], rtl: bool = True) -> List[Dict]:
    """Sort manga bubbles right-to-left (or left-to-right), top-to-bottom bands."""
    if not bubbles:
        return []
    # Bucket by vertical band (220px bands scale smoothly across typical manga heights)
    sorted_y = sorted(bubbles, key=lambda b: b["center"][1])
    bands: List[List[Dict]] = []
    for b in sorted_y:
        cy = b["center"][1]
        if not bands or abs(cy - bands[-1][0]["center"][1]) > 180:
            bands.append([b])
        else:
            bands[-1].append(b)
    ordered: List[Dict] = []
    for band in bands:
        band.sort(key=lambda b: -b["center"][0] if rtl else b["center"][0])
        ordered.extend(band)
    for idx, b in enumerate(ordered, start=1):
        b["id"] = idx
    return ordered


def _detect_with_tesseract(
    img: Image.Image,
    lang: str = "eng",
    min_conf: float = 45.0,
    tessdata: Optional[str] = None,
) -> List[Dict]:
    ocr_img, scale = _prepare_for_ocr(img)
    raw_words = _run_tesseract_tsv(ocr_img, psm=11, lang=lang, tessdata=tessdata)
    filtered: List[Dict] = []
    for w in raw_words:
        if not _is_valid_token(w["text"], w["conf"], min_conf):
            continue
        box = (
            int(w["x1"] / scale),
            int(w["y1"] / scale),
            int(w["x2"] / scale),
            int(w["y2"] / scale),
        )
        # Filter out non-bubble SFX/screentone artifacts while keeping words near bubble borders
        if _white_surround_ratio(img, box, pad=3) < 0.30:
            continue
        filtered.append(
            {
                "text": w["text"],
                "conf": w["conf"],
                "x1": box[0],
                "y1": box[1],
                "x2": box[2],
                "y2": box[3],
            }
        )
    lines = _group_words_into_lines(filtered)
    return _cluster_lines_into_bubbles(img, lines)


def _encode_ocrspace_jpeg(img: Image.Image) -> tuple[bytes, float]:
    """Encode image sharply while staying under OCR.space free tier 1MB upload limit."""
    for max_dim, qual in ((2200, 94), (1900, 90), (1600, 84)):
        if max(img.size) > max_dim:
            ratio = max_dim / max(img.size)
            send_img = img.resize(
                (int(img.width * ratio), int(img.height * ratio)),
                Image.Resampling.LANCZOS,
            )
        else:
            ratio = 1.0
            send_img = img
        buf = io.BytesIO()
        send_img.save(buf, format="JPEG", quality=qual)
        raw = buf.getvalue()
        if len(raw) <= 950_000 or max_dim == 1600:
            return raw, ratio
    return raw, ratio


def _detect_with_ocrspace(
    img: Image.Image,
    api_key: Optional[str] = None,
    language: str = "eng",
) -> List[Dict]:
    """Optional free HTTP OCR fallback (OCR.space) when local Tesseract isn't available."""
    import base64

    key = api_key or os.environ.get("OCRSPACE_API_KEY", "helloworld")
    raw_bytes, ratio = _encode_ocrspace_jpeg(img)
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    data = urllib.parse.urlencode(
        {
            "apikey": key,
            "language": language,
            "isOverlayRequired": "true",
            "OCREngine": "2",
            "base64Image": f"data:image/jpeg;base64,{b64}",
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        "https://api.ocr.space/parse/image",
        data=data,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=35) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("IsErroredOnProcessing"):
        raise RuntimeError(f"OCR.space error: {payload.get('ErrorMessage')}")
    parsed = payload.get("ParsedResults") or []
    words: List[Dict] = []
    for res in parsed:
        overlay = res.get("TextOverlay", {})
        for ln in overlay.get("Lines", []):
            for wd in ln.get("Words", []):
                txt = _clean_word(wd.get("WordText", ""))
                if not txt:
                    continue
                x1 = int(wd["Left"] / ratio)
                y1 = int(wd["Top"] / ratio)
                x2 = int((wd["Left"] + wd["Width"]) / ratio)
                y2 = int((wd["Top"] + wd["Height"]) / ratio)
                if _white_surround_ratio(img, (x1, y1, x2, y2), pad=3) < 0.30:
                    continue
                words.append({"text": txt, "conf": 85.0, "x1": x1, "y1": y1, "x2": x2, "y2": y2})
    lines = _group_words_into_lines(words)
    return _cluster_lines_into_bubbles(img, lines)


def detect_bubbles(
    image_path: Path,
    ocr_engine: str = "auto",
    lang: str = "eng",
    min_conf: float = 45.0,
    rtl: bool = True,
    tessdata: Optional[str] = None,
    ocrspace_key: Optional[str] = None,
) -> List[Dict]:
    img = Image.open(image_path).convert("RGB")
    engine = ocr_engine
    if engine == "auto":
        engine = "tesseract" if is_tesseract_available() else "ocrspace"

    if engine == "tesseract":
        bubbles = _detect_with_tesseract(img, lang=lang, min_conf=min_conf, tessdata=tessdata)
    elif engine == "ocrspace":
        bubbles = _detect_with_ocrspace(img, api_key=ocrspace_key, language=lang)
    else:
        raise ValueError(f"Unknown OCR engine: {engine}")

    return _sort_reading_order(bubbles, rtl=rtl)
