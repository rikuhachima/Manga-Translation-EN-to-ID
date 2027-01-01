"""Zero-token EN -> ID translation backends with local JSON caching."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

DEFAULT_CACHE_PATH = Path.home() / ".cache" / "manga-tl" / "cache.json"


def normalize_ocr_for_mt(text: str) -> str:
    """Clean OCR artifacts so machine translation reads comic lines naturally."""
    # Rejoin hyphenated line breaks like "PREPARA- TIONS" or "PREPARA-\nTIONS"
    text = re.sub(r"([A-Za-z])-\s+([A-Za-z])", r"\1\2", text)
    # Collapse whitespace
    text = re.sub(r"\s+", " ", text).strip()
    # Normalize odd OCR quotes/pipes
    text = text.replace("|", "I").replace("“", '"').replace("”", '"').replace("’", "'")
    # Convert ALL-CAPS English manga dialogue to sentence-like case so MT doesn't treat words as acronyms
    letters = [c for c in text if c.isalpha()]
    if letters and sum(1 for c in letters if c.isupper()) / len(letters) > 0.8:
        low = text.lower()
        # Keep standalone "I" and contractions capitalized
        low = re.sub(r"\bi\b", "I", low)
        low = re.sub(r"\bi(['’](?:m|ll|ve|d|re))\b", r"I\1", low)
        # Capitalize first letter of sentences
        low = re.sub(
            r"(^|[.!?]\s+)([a-z])",
            lambda m: m.group(1) + m.group(2).upper(),
            low,
        )
        text = low
    return text


def apply_case(text: str, mode: str = "upper") -> str:
    if mode == "upper":
        return text.upper()
    if mode == "normal":
        return text
    return text


_KASUAL = {
    "anda sekalian": "kalian",
    "anda": "kamu",
    "saya": "aku",
    "tetapi": "tapi",
    "mengapa": "kenapa",
    "kau": "kamu",
}
STYLES: Dict[str, Dict[str, str]] = {
    "otomatis": {},
    "kasual": _KASUAL,
    "santai": {
        **_KASUAL,
        "anda": "kau",
        "kamu": "kau",
        "kau": "kau",
        "tidak": "nggak",
        "sudah": "udah",
        "hanya": "cuma",
        "bagaimana": "gimana",
    },
    "formal": {
        "aku": "saya",
        "kamu": "Anda",
        "kau": "Anda",
        "tapi": "tetapi",
        "gak": "tidak",
        "nggak": "tidak",
        "enggak": "tidak",
        "udah": "sudah",
        "cuma": "hanya",
        "gimana": "bagaimana",
        "kenapa": "mengapa",
    },
}


# Only split -ku/-mu after these known words, so "buku" or "ilmu" stay intact
_STEMS = frozenset(
    "rumah buku nama ibu ayah adik kakak anak teman istri suami keluarga orang tangan kaki kepala mata wajah hati tubuh suara hidup kamar mobil motor uang baju sepatu tas ponsel pekerjaan tugas guru murid bos musuh kekuatan jurus pedang ilmu mimpi janji pesan jawaban pertanyaan masalah pikiran perasaan cinta dunia tempat sekolah desa kota negara untuk dengan kepada pada dari tentang bersama tanpa seperti membantu melihat menunggu mencintai membunuh menyelamatkan memanggil mengerti percaya memberi mencari melindungi mengalahkan menemui persiapan halaman rencana liburan".split()
)


def _split_suffixes(text: str) -> str:
    """Formal style: "rumahmu" -> "rumah Anda", "bukuku" -> "buku saya"."""

    def repl(m: re.Match) -> str:
        stem, suffix = m.group(1), m.group(2)
        if stem.lower() not in _STEMS:
            return m.group(0)
        return stem + " " + ("saya" if suffix.lower() == "ku" else "Anda")

    return re.sub(r"\b([A-Za-z]+)(ku|mu)\b", repl, text, flags=re.IGNORECASE)


def apply_style(text: str, style: str = "kasual") -> str:
    """Swap whole Indonesian words according to the chosen style."""
    table = STYLES.get(style, {})
    if not table:
        return text
    if style == "formal":
        text = _split_suffixes(text)
    # Longest first, so "anda sekalian" wins over "anda"
    keys = sorted(table, key=len, reverse=True)
    pattern = r"\b(" + "|".join(keys) + r")\b"

    def repl(m: re.Match) -> str:
        word = m.group(0)
        new = table[word.lower()]
        start = re.search(r"(^|[.!?…]\s*)[\"'(]*$", m.string[: m.start()])
        # "Anda" is always capitalised, so only keep the capital at sentence start
        if word[0].isupper() and (word.lower().split()[0] != "anda" or start):
            new = new[0].upper() + new[1:]
        return new

    text = re.sub(pattern, repl, text, flags=re.IGNORECASE)
    if style == "santai":
        # Possessive: "persiapan kau" -> "persiapanmu"
        text = re.sub(
            r"\b([A-Za-z]+) kau\b",
            lambda m: m.group(1) + "mu" if m.group(1).lower() in _STEMS else m.group(0),
            text,
            flags=re.IGNORECASE,
        )
    return text


_INTERJECTION_RE = re.compile(
    r"^(?:a+h+|e+h+|o+h+|u+g*h+|h+m+|h+a+h*|h+e+h+|p+f+t+|k+y+a+|m+m+|w+o+w+|s+h+h+)[.!?…~-]*$",
    re.IGNORECASE,
)


def should_skip_translation(text: str) -> bool:
    """Skip pure punctuation/symbols or short comic interjections (e.g. '!', 'AHH...')."""
    stripped = text.strip()
    if not any(ch.isalpha() for ch in stripped):
        return True
    if _INTERJECTION_RE.match(stripped):
        return True
    return False


class TranslationCache:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or DEFAULT_CACHE_PATH
        self._data: Dict[str, str] = {}
        self._dirty = False
        self._load()

    def _load(self) -> None:
        try:
            if self.path.exists():
                self._data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self._data = {}

    def get(self, key: str) -> Optional[str]:
        return self._data.get(key)

    def set(self, key: str, value: str) -> None:
        self._data[key] = value
        self._dirty = True

    def save(self) -> None:
        if not self._dirty:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self._dirty = False
        except Exception:
            pass


def _translate_google(text: str, src: str, dest: str, timeout: float = 12.0) -> str:
    params = urllib.parse.urlencode(
        {"client": "gtx", "sl": src, "tl": dest, "dt": "t", "q": text}
    )
    url = f"https://translate.googleapis.com/translate_a/single?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Android; Linux) manga-tl/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    parts = [seg[0] for seg in payload[0] if seg and seg[0]]
    return "".join(parts).strip()


def _translate_mymemory(text: str, src: str, dest: str, timeout: float = 12.0) -> str:
    params = urllib.parse.urlencode({"q": text, "langpair": f"{src}|{dest}"})
    url = f"https://api.mymemory.translated.net/get?{params}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Android; Linux) manga-tl/1.0"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    translated = payload.get("responseData", {}).get("translatedText", "")
    return str(translated).strip()


def _translate_libre(
    text: str, src: str, dest: str, libre_url: str, timeout: float = 20.0
) -> str:
    data = json.dumps(
        {"q": text, "source": src, "target": dest, "format": "text"}
    ).encode("utf-8")
    req = urllib.request.Request(
        libre_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return str(payload.get("translatedText", "")).strip()


def translate_lines(
    texts: List[str],
    src: str = "en",
    dest: str = "id",
    provider: str = "google",
    libre_url: str = "http://127.0.0.1:5000/translate",
    case_mode: str = "upper",
    cache: Optional[TranslationCache] = None,
    style: str = "kasual",
) -> List[str]:
    """Translate a list of comic bubble strings without AI tokens."""
    if not texts:
        return []
    if provider == "manual":
        return [apply_case(normalize_ocr_for_mt(t), case_mode) for t in texts]

    cache = cache or TranslationCache()
    results: List[str] = [""] * len(texts)
    pending_idx: List[int] = []
    pending_norm: List[str] = []

    for i, raw in enumerate(texts):
        norm = normalize_ocr_for_mt(raw)
        if should_skip_translation(norm):
            results[i] = raw.strip()
            continue
        ckey = f"{provider}:{src}->{dest}:{norm}"
        cached = cache.get(ckey)
        if cached is not None:
            results[i] = apply_case(apply_style(cached, style), case_mode)
            continue
        pending_idx.append(i)
        pending_norm.append(norm)

    if pending_norm:
        # Try single-call translation with a separator marker for Google Translate (fast)
        translated_pending: Optional[List[str]] = None
        if provider == "google" and len(pending_norm) > 1:
            sep = "\n[[[SEP]]]\n"
            try:
                joined = _translate_google(sep.join(pending_norm), src, dest)
                split = [s.strip() for s in re.split(r"\[\[\[\s*SEP\s*\]\]\]", joined)]
                if len(split) == len(pending_norm):
                    translated_pending = split
            except Exception:
                translated_pending = None

        if translated_pending is None:
            translated_pending = []
            for norm in pending_norm:
                out = ""
                try:
                    if provider == "google":
                        out = _translate_google(norm, src, dest)
                    elif provider == "mymemory":
                        out = _translate_mymemory(norm, src, dest)
                    elif provider == "libre":
                        out = _translate_libre(norm, src, dest, libre_url)
                    else:
                        raise ValueError(f"Unknown provider: {provider}")
                except Exception:
                    # Fallback chain: google -> mymemory -> original
                    if provider == "google":
                        try:
                            out = _translate_mymemory(norm, src, dest)
                        except Exception:
                            out = norm
                    else:
                        out = norm
                if "*" in out and "*" not in norm:
                    out = norm
                translated_pending.append(out or norm)

        for idx, norm, out in zip(pending_idx, pending_norm, translated_pending):
            ckey = f"{provider}:{src}->{dest}:{norm}"
            cache.set(ckey, out)
            results[idx] = apply_case(apply_style(out, style), case_mode)

        cache.save()

    return results
