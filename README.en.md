# Scanned-PDF OCR Studio

Turn **image-only scanned PDFs** into **searchable PDF/A** files with an *invisible* OCR text layer — the page pixels stay untouched, but every word becomes selectable, copyable and searchable. Ships with a self-hosted web UI, Docker-first deployment, and optional cloud OCR.

[![License: MIT](https://img.shields.io/badge/license-MIT-3b5bff.svg)](LICENSE)
[![Docker](https://img.shields.io/badge/docker-ready-2496ED.svg)](#quickstart-docker)
[![Offline by default](https://img.shields.io/badge/offline-by%20default-34d399.svg)](#recognition-engines)

**Keywords**: scanned PDF OCR · searchable PDF · OCR text layer · OCRmyPDF · Tesseract · RapidOCR · PaddleOCR · PDF/A-2b · document digitization · self-hosted OCR · Docker OCR web UI · Chinese OCR

![Overview](assets/screenshots/01-overview.png)

## Why it exists

After printing, stamping and scanning, a contract becomes a stack of page images: no search, no copy, and naive OCR either wrecks the layout or splits serial numbers into `F S J C - 2 0 2 6`.

This project does three things:

1. **Recognize** with RapidOCR (default, Chinese-first), Tesseract 5, or the optional PaddleOCR hosted API.
2. **Overlay** the result as an invisible text layer (PDF text rendering mode 3), positioned on each character box from the recognizer — the picture is unchanged, the text is real.
3. **Archive** as PDF/A-2b (via Ghostscript), so the file still opens a decade from now.

Around it: a web workbench with drag-and-drop upload, a concurrent queue, stage progress, side-by-side page preview, full text view, keyword hit-rate checker and a live log terminal.

## Features

- **Two offline engines** — RapidOCR (PP-OCR models) and Tesseract 5 with `tessdata_best`; no network, no uploads.
- **Pixel-identical output** — measured mean pixel delta 0.06/255 on two-page samples; only 0.03–0.04 % of pixels differ by > 16.
- **PDF/A-2b** archival output, or plain PDF if you prefer.
- **Invisible text layer** — copy, search and highlight work; the scan still looks like a scan.
- **Web UI** — multi-file queue, per-stage progress, retry, delete, page preview, text view, keyword hit-rate test, logs, dark/light themes.
- **Optional cloud engine** — PaddleOCR official API (`PP-OCRv6`, `PaddleOCR-VL-1.6` …), no local model deployment; token lives in `data/config.json`, empty means fully offline.
- **Single container** — `docker compose up -d`, state persisted in `./data`.
- **No frontend build** — plain HTML/CSS/JS, works on an intranet with zero CDN access.

| Page preview (source vs result) | Invisible text layer |
|---|---|
| ![preview](assets/screenshots/02-page-preview.png) | ![text](assets/screenshots/03-text-layer.png) |

## Quickstart (Docker)

```bash
git clone https://github.com/Jeephan/scanned-pdf-ocr-studio.git
cd scanned-pdf-ocr-studio
docker compose up -d --build
# open http://localhost:8848
```

Or without compose:

```bash
docker build -t ocr-studio .
docker run -d --name ocr-studio -p 8848:8848 -v "$PWD/data:/data" ocr-studio
```

The image builds on the [official OCRmyPDF image](https://hub.docker.com/r/jbarlow83/ocrmypdf) and adds `chi_sim` language data, a WenQuanYi TrueType CJK font (needed by reportlab when compositing the text layer) and RapidOCR. First build pulls ~1.5–2 GB; allow ≥ 2 GB RAM (~200–400 MB peak per page).

## Run without Docker

```bash
python -m pip install -r requirements.txt
python -m pip install "ocrmypdf[rapidocr]"
python app/app.py         # → http://127.0.0.1:8848
```

Requires `ocrmypdf`, `tesseract` (with `chi_sim`), `ghostscript` and `qpdf` on `PATH`.

| Env | Default | Meaning |
|---|---|---|
| `OCRUI_PORT` | `8848` | listen port |
| `OCRUI_DATA` | `<repo>/data` | jobs, uploads, output, `config.json` |
| `OCRUI_ROOT` | repo root | install root |
| `OCRUI_ENV` | `<root>/env` | optional conda/micromamba prefix prepended to `PATH` |

## Recognition engines

| Engine | Where | Best for | Output | Speed (2-page sample, 3.9 GB RAM) |
|---|---|---|---|---|
| **RapidOCR** (default) | local | Chinese contracts, serial numbers, amounts | searchable PDF/A-2b | ~80 s first run, then 3–6 s/page |
| **Tesseract 5** (`tessdata_best`) | local | English-heavy, weak machines | searchable PDF/A-2b | ~2 s/page |
| **PaddleOCR API** (optional) | cloud | handwriting, rare glyphs, tables/formulas | searchable PDF or Markdown | 6-page contract ≈ 1 m 43 s |

Keyword hit rate on the same samples: RapidOCR **6/6** and **7/7** (rotated 2°, noisy, JPEG-compressed, one page upside down); Tesseract 4/6 and 5/7.

## Cloud engine (optional)

1. Grab an **Access Token** from [AI Studio · PaddleOCR](https://aistudio.baidu.com/paddleocr) (top-right “API”).
2. Open “API 设置” in the UI, paste the token, hit **Test connection** (checks a non-existent job — no quota used), save.
3. Switch the engine to **PaddleOCR (cloud)** and pick a model.

`PP-OCRv6` (default) returns page image plus character boxes in **pixel coordinates**; this project downloads each page image to measure its pixel size, maps boxes to PDF points, writes them as Tr-3 invisible text with a CJK TrueType font, then merges the overlay with `pikepdf`. `scripts/check_cloud_layer.py` reports the pixel delta and draws every character box for visual verification.

Cloud mode **uploads the PDF to Baidu servers** — keep confidential files on the local engines. Free quota is per-account per day; keep documents ≤ 100 pages.

Details: [docs/CLOUD-API.md](docs/CLOUD-API.md).

## FAQ (short)

- **Does it alter my scan?** No — the overlay is invisible (render mode 3); mean pixel delta 0.06/255.
- **Why don't my serial numbers match?** RapidOCR's `return_word_box=True` inserts spaces between glyphs; the project disables it (`docker/patch_rapidocr.py`).
- **Why PDF/A-2b?** Archival standard: embedded fonts, normalized colour spaces. Switchable to plain PDF in the UI.
- **Old Windows box, no admin rights?** Works: micromamba + pip, no WSL, no Hyper-V — see [docs/DEPLOY-WINDOWS.md](docs/DEPLOY-WINDOWS.md).
- **Telemetry?** None. Files leave the machine only if you configure a cloud token *and* choose the cloud engine.

Full FAQ (Chinese): [docs/FAQ.md](docs/FAQ.md).

## Stack

FastAPI + uvicorn · plain HTML/CSS/JS · OCRmyPDF 17.x · RapidOCR (onnxruntime) · Tesseract 5 · Ghostscript · qpdf · pikepdf · reportlab · Pillow

## Contributing

Issues and PRs are welcome — language packs, batch tooling, deployment recipes, UI polish. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © scanned-pdf-ocr-studio contributors
