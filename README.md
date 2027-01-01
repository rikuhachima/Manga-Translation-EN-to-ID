# manga-tl (Terjemah Komik Tanpa Token AI)

Tool untuk mendeteksi teks Inggris pada halaman manga/komik, menghapus teks asli tanpa merusak *lineart*/balon dialog, menerjemahkan ke Bahasa Indonesia, lalu menuliskan ulang dengan font komik — **0 token AI**.

Proyek ini menyediakan **2 mode siap pakai**:
1. **GitHub Pages (`docs/index.html`)** — 100% statis di browser, **online 24/7 gratis selamanya & tidak pernah *sleep***. User cukup upload gambar dari Galeri HP/PC lalu download hasilnya.
2. **Python CLI + Web UI (`manga_tl.py` / `web_ui.py` / `Dockerfile`)** — bisa jalan lokal di Android/Termux/PC atau di-deploy ke **Render / Koyeb / Hugging Face Spaces** dengan Tesseract OCR offline.

---

## Struktur File
| File | Fungsi |
| :--- | :--- |
| `docs/index.html` | Aplikasi web statis lengkap untuk **GitHub Pages** (Canvas eraser + OCR.space / Tesseract.js + Google/MyMemory translate + Download) |
| `manga_tl.py` | CLI utama (`translate`, `render`, `web`, `check`) |
| `ocr.py` | Deteksi teks + pengelompokan balon (Tesseract lokal / fallback OCR.space) |
| `translator.py` | Normalisasi teks komik, backend terjemahan gratis, guard interjeksi, dan cache JSON |
| `renderer.py` | Penghapus teks *connected-component* & *typesetter* Pillow |
| `web_ui.py` | Web UI Python (`ThreadingHTTPServer`) dengan mode **Upload Gambar + Download** dan **Path Lokal** |
| `Dockerfile` / `render.yaml` / `requirements.txt` | Konfigurasi deploy server Python + Tesseract OCR |

---

## Cara Deploy ke GitHub Pages (Paling Mudah, Selalu Online 24/7)
1. Buat repository baru di GitHub (mis. `manga-tl`).
2. Upload seluruh isi folder ini (atau push via `git`) ke branch `main`.
3. Buka **Settings → Pages** di repository GitHub Anda.
4. Pada **Source**, pilih **Deploy from a branch** → branch **`main`**, folder **`/docs`** → klik **Save**.
5. Tunggu ~1 menit. Website Anda aktif selamanya di:
   ```
   https://<username>.github.io/<nama-repo>/
   ```
6. User tinggal membuka link itu di browser HP/PC → **Upload Gambar** → **Deteksi & Terjemahkan** → edit bila perlu → **Download**.

> **Catatan GitHub Pages:**
> - **OCR.space** (default) cepat dan akurat untuk font komik kapital. Jika kuota demo `helloworld` penuh, masukkan API key gratis Anda sendiri di bagian *Pengaturan opsional* (disimpan di `localStorage` browser).
> - **Tesseract.js** berjalan 100% di browser tanpa mengirim gambar ke server OCR luar.

---

## Cara Deploy Server Python (Opsional: Render / Docker)
Repo sudah dilengkapi `Dockerfile` (termasuk `tesseract-ocr`, `tesseract-ocr-eng`, dan font `ComingSoon.ttf`) serta `render.yaml`:
1. Push repo ke GitHub.
2. Di **Render.com**, pilih **New → Blueprint** (atau **Web Service → Docker**) lalu pilih repo GitHub Anda.
3. Server otomatis aktif dengan mode **Upload Gambar + Download**, bind ke `0.0.0.0` dan membaca env `PORT`.

---

## Cara Pakai Lokal di Android / Termux / PC
```bash
# Cek kesiapan
python manga_tl.py check

# Web UI (buka http://127.0.0.1:8080)
python manga_tl.py web --port 8080

# 1 halaman langsung
python manga_tl.py "/path/ke/halaman.webp" --debug

# 1 folder / chapter sekaligus
python manga_tl.py "/path/ke/folder" -o "/path/ke/folder_id"

# Render ulang setelah mengedit file *.bubbles.json
python manga_tl.py render "/path/ke/halaman.bubbles.json"
```

### Termux Permission
Jika di aplikasi Termux muncul `Permission denied` saat mengakses `/storage/emulated/0/...`:
```bash
termux-setup-storage
pkg install python python-pillow
cp -r ~/storage/shared/Documents/manga-tl ~/manga-tl
python ~/manga-tl/manga_tl.py web --port 8080
```
