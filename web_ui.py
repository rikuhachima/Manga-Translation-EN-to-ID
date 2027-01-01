"""Lightweight Web UI (ThreadingHTTPServer) supporting browser upload/download and local paths."""

from __future__ import annotations

import base64
import json
import mimetypes
import re
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict
from urllib.parse import parse_qs, urlparse

from manga_tl import process_single_page
from renderer import render_page

SESSION_ROOT = Path.home() / ".cache" / "manga-tl" / "web_sessions"
MAX_UPLOAD_BYTES = 18 * 1024 * 1024  # 18 MB safety cap

HTML_PAGE = r"""<!doctype html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>manga-tl — Terjemah Komik (0 Token AI)</title>
<style>
  :root {
    --bg: #0f1117; --card: #181b24; --border: #2a2f3e;
    --text: #eef1f7; --muted: #9aa3b5; --accent: #5b8cff; --ok: #34c759;
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); }
  header { padding: 14px 16px; border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; gap: 10px; }
  header h1 { margin: 0; font-size: 16px; }
  .badge { font-size: 11px; padding: 3px 8px; border-radius: 999px; background: #1e2d24; color: #5ee384; border: 1px solid #2b4c37; white-space: nowrap; }
  main { padding: 14px; max-width: 1180px; margin: 0 auto; display: grid; gap: 14px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px; }
  .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  input[type=text], select, textarea, input[type=number] {
    background: #10131a; color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 8px 10px; font-size: 13px;
  }
  input[type=text].path { flex: 1; min-width: 220px; }
  button, a.btn {
    background: var(--accent); color: #fff; border: 0; border-radius: 8px;
    padding: 9px 14px; font-size: 13px; font-weight: 600; cursor: pointer;
    text-decoration: none; display: inline-flex; align-items: center; justify-content: center;
  }
  button.secondary, a.btn.secondary { background: #262b38; color: var(--text); }
  button.ok, a.btn.ok { background: var(--ok); color: #06210d; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  .tabs { display: flex; gap: 6px; margin-bottom: 10px; }
  .tab { background: #12151d; border: 1px solid var(--border); color: var(--muted); padding: 6px 12px; border-radius: 8px; font-size: 12px; cursor: pointer; }
  .tab.active { background: #223052; border-color: var(--accent); color: #fff; }
  .dropzone {
    border: 2px dashed var(--border); border-radius: 10px; padding: 18px; text-align: center;
    background: #12151d; cursor: pointer; transition: border-color .15s;
  }
  .dropzone.drag { border-color: var(--accent); background: #171f33; }
  .dropzone input { display: none; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  @media (max-width: 820px) { .grid { grid-template-columns: 1fr; } }
  img.preview { width: 100%; border-radius: 8px; border: 1px solid var(--border); background: #090a0e; }
  .bubble-list { display: grid; gap: 10px; max-height: 70vh; overflow-y: auto; }
  .bubble { background: #12151d; border: 1px solid var(--border); border-radius: 10px; padding: 10px; display: grid; gap: 6px; }
  .bubble.skipped { opacity: 0.5; }
  .bubble-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 12px; color: var(--muted); }
  .bubble textarea { width: 100%; min-height: 48px; resize: vertical; }
  .status { font-size: 12px; color: var(--muted); margin-top: 8px; }
  label.inline { display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: var(--muted); }
</style>
</head>
<body>
<header>
  <h1>manga-tl — Terjemah Komik</h1>
  <span class="badge">0 Token AI</span>
</header>
<main>
  <section class="card">
    <div class="tabs">
      <button type="button" id="tabUpload" class="tab active" onclick="setMode('upload')">Upload Gambar</button>
      <button type="button" id="tabPath" class="tab" onclick="setMode('path')">Path Lokal (Android/PC)</button>
    </div>

    <div id="modeUpload">
      <label class="dropzone" id="dropzone">
        <input id="fileInput" type="file" accept="image/*" onchange="onFilePicked(this.files[0])">
        <div id="dropText"><strong>Ketuk untuk pilih gambar komik</strong><br><span style="font-size:12px;color:var(--muted)">atau seret & lepas PNG / JPG / WebP ke sini</span></div>
      </label>
    </div>

    <div id="modePath" style="display:none;">
      <input id="imgPath" class="path" style="width:100%" type="text" placeholder="/storage/emulated/0/Download/komik/1.webp">
    </div>

    <div class="row" style="margin-top:10px;">
      <select id="ocrEngine">
        <option value="auto">OCR: Auto</option>
        <option value="tesseract">Tesseract (Offline)</option>
        <option value="ocrspace">OCR.space (Gratis)</option>
      </select>
      <select id="provider">
        <option value="google">Translate: Google (Gratis)</option>
        <option value="mymemory">MyMemory (Gratis)</option>
        <option value="manual">Manual</option>
      </select>
      <select id="orderMode">
        <option value="rtl">Baca: Manga (Kanan → Kiri)</option>
        <option value="ltr">Baca: Komik (Kiri → Kanan)</option>
      </select>
      <button id="btnScan" onclick="runTranslate()">Deteksi & Terjemahkan</button>
    </div>
    <div id="status" class="status">Pilih gambar halaman komik lalu klik Deteksi & Terjemahkan.</div>
  </section>

  <section id="workspace" class="grid" style="display:none;">
    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:8px;">
        <strong style="font-size:13px;">Preview</strong>
        <div class="row">
          <button class="secondary" onclick="toggleImg()">Tukar Asli / Hasil</button>
          <a id="btnDownload" class="btn ok" href="#" download>Download</a>
        </div>
      </div>
      <img id="previewImg" class="preview" alt="Preview">
      <div id="outPathInfo" class="status"></div>
    </div>

    <div class="card">
      <div class="row" style="justify-content:space-between;margin-bottom:10px;">
        <strong style="font-size:13px;">Balon Dialog (<span id="bubbleCount">0</span>)</strong>
        <button class="ok" id="btnRender" onclick="rerender()">Render Ulang</button>
      </div>
      <div id="bubbles" class="bubble-list"></div>
    </div>
  </section>
</main>
<script>
let mode = "upload";
let pickedFile = null;
let state = { session: null, source: "", output: "", bubbles: [], showOrig: false };

function setMode(m) {
  mode = m;
  document.getElementById("tabUpload").classList.toggle("active", m === "upload");
  document.getElementById("tabPath").classList.toggle("active", m === "path");
  document.getElementById("modeUpload").style.display = m === "upload" ? "block" : "none";
  document.getElementById("modePath").style.display = m === "path" ? "block" : "none";
}

function setStatus(msg) {
  document.getElementById("status").textContent = msg;
}

function onFilePicked(file) {
  if (!file) return;
  pickedFile = file;
  document.getElementById("dropText").innerHTML =
    `<strong>${escapeHtml(file.name)}</strong><br><span style="font-size:12px;color:var(--muted)">${Math.round(file.size/1024)} KB — siap diproses</span>`;
}

const dz = document.getElementById("dropzone");
dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag"); });
dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
dz.addEventListener("drop", (e) => {
  e.preventDefault();
  dz.classList.remove("drag");
  if (e.dataTransfer.files && e.dataTransfer.files[0]) onFilePicked(e.dataTransfer.files[0]);
});

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(new Error("Gagal membaca file"));
    r.readAsDataURL(file);
  });
}

async function runTranslate() {
  const btn = document.getElementById("btnScan");
  btn.disabled = true;
  try {
    const ocr = document.getElementById("ocrEngine").value;
    const provider = document.getElementById("provider").value;
    const rtl = document.getElementById("orderMode").value === "rtl";
    let res;
    if (mode === "upload") {
      if (!pickedFile) throw new Error("Pilih file gambar terlebih dahulu.");
      setStatus("Mengunggah gambar & menjalankan OCR + terjemahan...");
      const dataUrl = await fileToDataUrl(pickedFile);
      res = await fetch("/api/upload", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ filename: pickedFile.name, data_url: dataUrl, ocr, provider, rtl }),
      });
    } else {
      const path = document.getElementById("imgPath").value.trim();
      if (!path) throw new Error("Path gambar masih kosong.");
      setStatus("Menjalankan OCR & terjemahan...");
      res = await fetch("/api/translate", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({ path, ocr, provider, rtl }),
      });
    }
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Gagal memproses");
    state = {
      session: data.session || null,
      source: data.source,
      output: data.output,
      bubbles: data.bubbles,
      showOrig: false,
    };
    document.getElementById("workspace").style.display = "grid";
    renderBubbleList();
    updatePreview();
    setStatus(`Selesai! ${data.bubbles.length} balon terdeteksi. Edit bila perlu lalu klik Render Ulang.`);
  } catch (err) {
    setStatus("Error: " + err.message);
  } finally {
    btn.disabled = false;
  }
}

function renderBubbleList() {
  document.getElementById("bubbleCount").textContent = state.bubbles.length;
  const wrap = document.getElementById("bubbles");
  wrap.innerHTML = "";
  state.bubbles.forEach((b, idx) => {
    const div = document.createElement("div");
    div.className = "bubble" + (b.skip ? " skipped" : "");
    div.innerHTML = `
      <div class="bubble-head">
        <span><strong>#${b.id}</strong> — ${escapeHtml(b.text_en || "")}</span>
        <label class="inline"><input type="checkbox" ${b.skip ? "checked" : ""} onchange="toggleSkip(${idx}, this.checked)"> Lewati</label>
      </div>
      <textarea onchange="updateText(${idx}, this.value)">${escapeHtml(b.text_id || "")}</textarea>
      <div class="row">
        <label class="inline">Font px: <input type="number" style="width:68px" min="10" max="54" placeholder="Auto" value="${b.font_size || ""}" onchange="updateFont(${idx}, this.value)"></label>
        <label class="inline"><input type="checkbox" ${b.white_halo ? "checked" : ""} onchange="updateHalo(${idx}, this.checked)"> Halo putih</label>
      </div>
    `;
    wrap.appendChild(div);
  });
}

function escapeHtml(s) {
  return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}
function toggleSkip(i, v) { state.bubbles[i].skip = v; renderBubbleList(); }
function updateText(i, v) { state.bubbles[i].text_id = v; }
function updateFont(i, v) { state.bubbles[i].font_size = v ? parseInt(v, 10) : null; }
function updateHalo(i, v) { state.bubbles[i].white_halo = v; }

function updatePreview() {
  const target = state.showOrig ? state.source : state.output;
  const dl = document.getElementById("btnDownload");
  if (state.session) {
    const role = state.showOrig ? "src" : "out";
    document.getElementById("previewImg").src = `/api/session-image?session=${encodeURIComponent(state.session)}&role=${role}&t=${Date.now()}`;
    dl.href = `/api/download?session=${encodeURIComponent(state.session)}`;
    dl.style.display = "inline-flex";
    document.getElementById("outPathInfo").textContent = state.showOrig ? "Menampilkan: Gambar Asli" : "Menampilkan: Hasil Terjemahan";
  } else {
    document.getElementById("previewImg").src = `/api/image?path=${encodeURIComponent(target)}&t=${Date.now()}`;
    dl.href = `/api/image?path=${encodeURIComponent(state.output)}&download=1`;
    dl.style.display = "inline-flex";
    document.getElementById("outPathInfo").textContent = (state.showOrig ? "Asli: " : "Hasil: ") + target;
  }
}
function toggleImg() { state.showOrig = !state.showOrig; updatePreview(); }

async function rerender() {
  const btn = document.getElementById("btnRender");
  btn.disabled = true;
  setStatus("Merender ulang...");
  try {
    const res = await fetch("/api/render", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(state),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Gagal render");
    state.showOrig = false;
    updatePreview();
    setStatus("Render ulang selesai!");
  } catch (err) {
    setStatus("Error: " + err.message);
  } finally {
    btn.disabled = false;
  }
}
</script>
</body>
</html>
"""


def _safe_filename(name: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(name).name).strip("._")
    if not clean:
        clean = "page.png"
    ext = Path(clean).suffix.lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}:
        clean = f"{clean}.png"
    return clean


def _get_session_files(session_id: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"[0-9a-f]{32}", session_id or ""):
        raise ValueError("Session ID tidak valid")
    sdir = SESSION_ROOT / session_id
    meta = sdir / "meta.json"
    if not meta.is_file():
        raise FileNotFoundError("Session tidak ditemukan")
    info = json.loads(meta.read_text(encoding="utf-8"))
    return Path(info["source"]), Path(info["output"])


class MangaTLHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, payload: Dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, as_attachment: bool = False) -> None:
        mime = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if as_attachment:
            self.send_header(
                "Content-Disposition", f'attachment; filename="{path.name}"'
            )
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self) -> Dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length > MAX_UPLOAD_BYTES * 2:
            raise ValueError("Payload terlalu besar")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if parsed.path == "/health":
            self._send_json({"ok": True})
            return

        qs = parse_qs(parsed.query)
        try:
            if parsed.path == "/api/session-image":
                sid = (qs.get("session") or [""])[0]
                role = (qs.get("role") or ["out"])[0]
                src, out = _get_session_files(sid)
                self._send_file(src if role == "src" else out)
                return

            if parsed.path == "/api/download":
                sid = (qs.get("session") or [""])[0]
                _, out = _get_session_files(sid)
                self._send_file(out, as_attachment=True)
                return

            if parsed.path == "/api/image":
                raw_path = (qs.get("path") or [""])[0]
                download = (qs.get("download") or ["0"])[0] == "1"
                p = Path(raw_path)
                if not p.is_file():
                    self._send_json({"error": "File tidak ditemukan"}, 404)
                    return
                self._send_file(p, as_attachment=download)
                return
        except Exception as exc:
            self._send_json({"error": str(exc)}, 400)
            return

        self._send_json({"error": "Not found"}, 404)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            body = self._read_json()

            if parsed.path == "/api/upload":
                data_url = str(body.get("data_url", ""))
                if "," not in data_url:
                    self._send_json({"error": "Format gambar tidak valid"}, 400)
                    return
                raw = base64.b64decode(data_url.split(",", 1)[1])
                if len(raw) > MAX_UPLOAD_BYTES:
                    self._send_json({"error": "Ukuran file maksimal 18 MB"}, 400)
                    return
                sid = uuid.uuid4().hex
                sdir = SESSION_ROOT / sid
                sdir.mkdir(parents=True, exist_ok=True)
                safe_name = _safe_filename(body.get("filename", "page.png"))
                src_path = sdir / safe_name
                src_path.write_bytes(raw)
                res = process_single_page(
                    img_path=src_path,
                    out_dir=sdir,
                    ocr_engine=body.get("ocr", "auto"),
                    provider=body.get("provider", "google"),
                    rtl=bool(body.get("rtl", True)),
                    debug=False,
                )
                (sdir / "meta.json").write_text(
                    json.dumps(
                        {"source": res["source"], "output": res["output"]},
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                res["session"] = sid
                self._send_json(res)
                return

            if parsed.path == "/api/translate":
                img_path = Path(body.get("path", "")).expanduser()
                if not img_path.is_file():
                    self._send_json({"error": f"File tidak ditemukan: {img_path}"}, 400)
                    return
                res = process_single_page(
                    img_path=img_path,
                    ocr_engine=body.get("ocr", "auto"),
                    provider=body.get("provider", "google"),
                    rtl=bool(body.get("rtl", True)),
                    debug=False,
                )
                self._send_json(res)
                return

            if parsed.path == "/api/render":
                sid = body.get("session")
                if sid:
                    src, out = _get_session_files(sid)
                else:
                    src = Path(body["source"])
                    out = Path(body["output"])
                bubbles = body["bubbles"]
                render_page(src_path=src, bubbles=bubbles, out_path=out)
                json_path = out.with_name(f"{src.stem}.bubbles.json")
                json_path.write_text(
                    json.dumps(
                        {"source": str(src), "output": str(out), "bubbles": bubbles},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                self._send_json({"output": str(out)})
                return

            self._send_json({"error": "Not found"}, 404)
        except Exception as exc:
            self._send_json({"error": str(exc)}, 500)


def run_server(host: str = "127.0.0.1", port: int = 8080) -> None:
    SESSION_ROOT.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer((host, port), MangaTLHandler)
    print(f"manga-tl Web UI aktif di http://{host}:{port}")
    print("Tekan Ctrl+C untuk berhenti.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()
