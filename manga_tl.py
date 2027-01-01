#!/usr/bin/env python3
"""manga-tl: Zero-AI-token manga translation & typesetting tool (EN -> ID)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from ocr import detect_bubbles, is_tesseract_available
from renderer import render_page, resolve_font
from translator import TranslationCache, translate_lines

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}


def collect_images(target: Path) -> List[Path]:
    if target.is_file():
        return [target]
    if target.is_dir():
        files = [
            p
            for p in sorted(target.iterdir())
            if p.is_file()
            and p.suffix.lower() in IMAGE_EXTS
            and not p.stem.endswith("_id")
            and not p.stem.endswith("_debug")
        ]
        return files
    raise FileNotFoundError(f"Path tidak ditemukan: {target}")


def process_single_page(
    img_path: Path,
    out_dir: Optional[Path] = None,
    suffix: str = "_id",
    ocr_engine: str = "auto",
    ocr_lang: str = "eng",
    min_conf: float = 45.0,
    rtl: bool = True,
    provider: str = "google",
    src_lang: str = "en",
    dest_lang: str = "id",
    libre_url: str = "http://127.0.0.1:5000/translate",
    case_mode: str = "upper",
    font_path: Optional[str] = None,
    quality: int = 92,
    save_json: bool = True,
    debug: bool = False,
    tessdata: Optional[str] = None,
    ocrspace_key: Optional[str] = None,
    cache: Optional[TranslationCache] = None,
) -> dict:
    dest_dir = out_dir or img_path.parent
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_img = dest_dir / f"{img_path.stem}{suffix}{img_path.suffix}"
    out_json = dest_dir / f"{img_path.stem}.bubbles.json"
    out_debug = dest_dir / f"{img_path.stem}_debug.png" if debug else None

    print(f"[1/3] OCR ({ocr_engine}): {img_path.name}")
    bubbles = detect_bubbles(
        img_path,
        ocr_engine=ocr_engine,
        lang=ocr_lang,
        min_conf=min_conf,
        rtl=rtl,
        tessdata=tessdata,
        ocrspace_key=ocrspace_key,
    )
    print(f"      -> {len(bubbles)} balon terdeteksi")

    print(f"[2/3] Translate ({provider}, {src_lang}->{dest_lang}, 0 token AI)")
    texts_en = [b["text_en"] for b in bubbles]
    texts_id = translate_lines(
        texts_en,
        src=src_lang,
        dest=dest_lang,
        provider=provider,
        libre_url=libre_url,
        case_mode=case_mode,
        cache=cache,
    )
    for b, tid in zip(bubbles, texts_id):
        b["text_id"] = tid

    if save_json:
        payload = {
            "source": str(img_path),
            "output": str(out_img),
            "font": resolve_font(font_path),
            "bubbles": bubbles,
        }
        out_json.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"      -> Metadata JSON: {out_json}")

    print(f"[3/3] Render: {out_img.name}")
    render_page(
        src_path=img_path,
        bubbles=bubbles,
        out_path=out_img,
        font_path=font_path,
        debug_path=out_debug,
        quality=quality,
    )
    if out_debug:
        print(f"      -> Debug overlay: {out_debug}")
    print(f"      -> Selesai: {out_img}")

    return {
        "source": str(img_path),
        "output": str(out_img),
        "json": str(out_json) if save_json else None,
        "debug": str(out_debug) if out_debug else None,
        "bubbles": bubbles,
    }


def render_from_json(
    json_path: Path,
    font_path: Optional[str] = None,
    quality: int = 92,
    debug: bool = False,
) -> Path:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    src_path = Path(data["source"])
    out_path = Path(data["output"])
    use_font = font_path or data.get("font")
    out_debug = out_path.with_name(f"{src_path.stem}_debug.png") if debug else None
    render_page(
        src_path=src_path,
        bubbles=data["bubbles"],
        out_path=out_path,
        font_path=use_font,
        debug_path=out_debug,
        quality=quality,
    )
    print(f"Re-rendered: {out_path}")
    return out_path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="manga-tl",
        description="Terjemahkan manga/komik Inggris ke Indonesia tanpa memakan token AI.",
    )
    sub = p.add_subparsers(dest="cmd")

    # translate command (also default when passing a file/folder directly)
    tp = sub.add_parser("translate", help="OCR + translate + render 1 halaman atau 1 folder")
    tp.add_argument("target", help="File gambar atau folder berisi halaman manga")
    tp.add_argument("-o", "--out-dir", help="Folder output (default: sama dengan sumber)")
    tp.add_argument("--suffix", default="_id", help="Akhiran nama file output (default: _id)")
    tp.add_argument(
        "--ocr",
        choices=["auto", "tesseract", "ocrspace"],
        default="auto",
        help="Mesin OCR (default: auto -> tesseract jika ada, fallback ocrspace)",
    )
    tp.add_argument("--ocr-lang", default="eng", help="Bahasa OCR (default: eng)")
    tp.add_argument("--ocrspace-key", help="API key OCR.space (opsional; default env/helloworld)")
    tp.add_argument("--tessdata", help="Folder tessdata custom untuk Tesseract")
    tp.add_argument("--min-conf", type=float, default=45.0, help="Batas minimum confidence OCR")
    tp.add_argument("--ltr", action="store_true", help="Urutan baca kiri-ke-kanan (komik barat)")
    tp.add_argument(
        "--provider",
        choices=["google", "mymemory", "libre", "manual"],
        default="google",
        help="Mesin terjemahan gratis tanpa token AI (default: google)",
    )
    tp.add_argument("--src", default="en", help="Bahasa asal (default: en)")
    tp.add_argument("--dest", default="id", help="Bahasa tujuan (default: id)")
    tp.add_argument(
        "--libre-url",
        default="http://127.0.0.1:5000/translate",
        help="Endpoint LibreTranslate jika pakai --provider libre",
    )
    tp.add_argument(
        "--case",
        choices=["upper", "normal", "keep"],
        default="upper",
        help="Format huruf hasil terjemahan (default: upper ala manga)",
    )
    tp.add_argument("--font", help="Path file font .ttf komik (default: ComingSoon.ttf)")
    tp.add_argument("--quality", type=int, default=92, help="Kualitas WebP/JPG (default: 92)")
    tp.add_argument("--no-json", action="store_true", help="Jangan simpan file .bubbles.json")
    tp.add_argument("--debug", action="store_true", help="Simpan gambar debug kotak deteksi")

    # render command (re-render after editing .bubbles.json)
    rp = sub.add_parser("render", help="Render ulang dari file .bubbles.json yang sudah diedit")
    rp.add_argument("json_file", help="Path file .bubbles.json")
    rp.add_argument("--font", help="Override path font .ttf")
    rp.add_argument("--quality", type=int, default=92)
    rp.add_argument("--debug", action="store_true")

    # web command
    wp = sub.add_parser("web", help="Jalankan Web UI lokal / server (default 127.0.0.1:8080)")
    wp.add_argument("--host", default=None, help="Bind host (default: 0.0.0.0 jika env PORT diset, selain itu 127.0.0.1)")
    wp.add_argument("--port", type=int, default=None, help="Port server (default: env PORT atau 8080)")

    # status command
    sub.add_parser("check", help="Cek kesiapan OCR, Pillow, dan font di perangkat ini")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    import os

    raw = list(sys.argv[1:] if argv is None else argv)
    known = {"translate", "render", "web", "check", "-h", "--help"}
    if raw and raw[0] not in known:
        raw.insert(0, "translate")

    parser = build_parser()
    args = parser.parse_args(raw)

    if args.cmd == "check":
        print("Pillow       : OK")
        print(f"Tesseract    : {'OK' if is_tesseract_available() else 'TIDAK ADA (pakai fallback OCR.space)'}")
        try:
            print(f"Default font : {resolve_font()}")
        except FileNotFoundError as exc:
            print(f"Default font : GAGAL ({exc})")
        return 0

    if args.cmd == "web":
        from web_ui import run_server

        env_port = os.environ.get("PORT")
        port = args.port if args.port is not None else int(env_port or "8080")
        host = args.host if args.host is not None else ("0.0.0.0" if env_port else "127.0.0.1")
        run_server(host=host, port=port)
        return 0

    if args.cmd == "render":
        render_from_json(
            Path(args.json_file),
            font_path=args.font,
            quality=args.quality,
            debug=args.debug,
        )
        return 0

    if args.cmd == "translate":
        target = Path(args.target)
        out_dir = Path(args.out_dir) if args.out_dir else None
        images = collect_images(target)
        if not images:
            print("Tidak ada gambar yang ditemukan.")
            return 1
        cache = TranslationCache()
        for idx, img_path in enumerate(images, start=1):
            print(f"\n=== Halaman {idx}/{len(images)} ===")
            process_single_page(
                img_path=img_path,
                out_dir=out_dir,
                suffix=args.suffix,
                ocr_engine=args.ocr,
                ocr_lang=args.ocr_lang,
                min_conf=args.min_conf,
                rtl=not args.ltr,
                provider=args.provider,
                src_lang=args.src,
                dest_lang=args.dest,
                libre_url=args.libre_url,
                case_mode=args.case,
                font_path=args.font,
                quality=args.quality,
                save_json=not args.no_json,
                debug=args.debug,
                tessdata=args.tessdata,
                ocrspace_key=args.ocrspace_key,
                cache=cache,
            )
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
