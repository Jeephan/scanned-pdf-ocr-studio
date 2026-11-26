"""Scanned-PDF OCR Studio · backend service (FastAPI + OCRmyPDF, offline by default).

Run:  python app.py            → http://127.0.0.1:8848
Env:  OCRUI_ROOT  (repo/install root, default: parent of this file)
      OCRUI_DATA  (runtime data: jobs/uploads/output/config, default: <root>/data)
      OCRUI_ENV   (optional conda/venv prefix to prepend to PATH, e.g. micromamba env)
      OCRUI_PORT  (default 8848)
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

import cloud_api
from cloud_api import (CloudError, DEFAULT_BASE as CLOUD_BASE, DOC_MODELS, MODEL_CATALOG,
                       PaddleClient, build_page_overlay, image_size_of, is_ocr_model,
                       merge_overlays, page_box_pt, parse_md_pages, parse_ocr_pages)

_HERE = Path(__file__).resolve().parent
BASE = Path(os.environ.get("OCRUI_ROOT") or _HERE.parent).resolve()
DATA = Path(os.environ.get("OCRUI_DATA") or (BASE / "data")).resolve()
WEB = _HERE
JOBS_DIR = DATA / "jobs"
UPL_DIR = DATA / "uploads"
OUT_DIR = DATA / "output"
STATIC = WEB / "static"
CFG_PATH = DATA / "config.json"
USER_WORDS = Path(os.environ.get("OCRUI_USER_WORDS") or (DATA / "user_words.txt"))

_DEFAULT_CFG = {
    "paddle": {
        "base_url": CLOUD_BASE,
        "token": "",
        "model": "PP-OCRv6",
        "orientation": False,
        "unwarp": False,
        "visualize": True,
        "request_timeout": 180,
        "poll_timeout": 1800,
    }
}
_cfg_lock = threading.Lock()
_cfg: dict | None = None


def get_config() -> dict:
    global _cfg
    with _cfg_lock:
        if _cfg is None:
            try:
                _cfg = json.loads(CFG_PATH.read_text(encoding="utf-8"))
            except Exception:
                _cfg = json.loads(json.dumps(_DEFAULT_CFG))
            _cfg.setdefault("paddle", {})
            for k, v in _DEFAULT_CFG["paddle"].items():
                _cfg["paddle"].setdefault(k, v)
        return _cfg


def save_config(cfg: dict) -> None:
    global _cfg
    with _cfg_lock:
        _cfg = cfg
        tmp = CFG_PATH.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(CFG_PATH)


def mask_token(t: str) -> str:
    t = (t or "").strip()
    if not t:
        return ""
    return (t[:4] + "…" + t[-4:]) if len(t) > 12 else "已保存"

# Runtime environment: only affects this process. OCRUI_ENV points at a conda/micromamba env
# (native Windows install); in Docker / system installs it is simply absent.
_ENV = Path(os.environ["OCRUI_ENV"]) if os.environ.get("OCRUI_ENV") else (BASE / "env")
if _ENV.is_dir():
    os.environ["PATH"] = os.pathsep.join([
        str(_ENV), str(_ENV / "Library" / "bin"), str(_ENV / "Scripts"),
        str(_ENV / "Library" / "mingw-w64" / "bin"), str(_ENV / "Library" / "usr" / "bin"),
        os.environ.get("PATH", ""),
    ])
    if (_ENV / "share" / "tessdata").is_dir():
        os.environ["TESSDATA_PREFIX"] = str(_ENV / "share" / "tessdata")
os.environ.setdefault("OMP_NUM_THREADS", "2")

for p in (JOBS_DIR, UPL_DIR, OUT_DIR):
    p.mkdir(parents=True, exist_ok=True)

MAX_CONCURRENT = 2
_sem = threading.Semaphore(MAX_CONCURRENT)
_jobs: dict[str, dict] = {}
_lock = threading.Lock()
_thumb_cache: dict[tuple[str, int, str], bytes] = {}

STAGE_RULES = [
    ("正在分析页面", re.compile(r"facing|rotation|deskew|Rotating", re.I)),
    ("正在识别文字", re.compile(r"[tesseract]|rapidocr|OCR\b|Parsing", re.I)),
    ("正在重建 PDF", re.compile(r"Postprocessing|Grafting|converting|PDF/A|Optimiz", re.I)),
]


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def save_job(j: dict) -> None:
    tmp = JOBS_DIR / f"{j['id']}.json.tmp"
    tmp.write_text(json.dumps(j, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(JOBS_DIR / f"{j['id']}.json")


def load_jobs() -> None:
    for f in sorted(JOBS_DIR.glob("*.json")):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if j.get("status") in ("queued", "running"):
            j["status"] = "error"
            j["error"] = "服务重启，任务中断，可重新提交"
        _jobs[j["id"]] = j


def pages_of(path: Path) -> int:
    try:
        import pikepdf
        with pikepdf.open(path) as pdf:
            return len(pdf.pages)
    except Exception:
        return 0


def text_of(path: Path) -> list[str]:
    import pypdfium2 as pdfium
    pages: list[str] = []
    doc = pdfium.PdfDocument(str(path))
    for i in range(len(doc)):
        try:
            pages.append(doc[i].get_textpage().get_text_range())
        except Exception:
            pages.append("")
    return pages


def render_thumb(path: Path, page: int, width: int = 900) -> bytes:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(path))
    if page < 0 or page >= len(doc):
        raise HTTPException(404, "页码超出范围")
    pg = doc[page]
    w_pt = pg.get_width()
    scale = max(0.4, min(3.0, width / max(1.0, w_pt)))
    pil = pg.render(scale=scale).to_pil().convert("RGB")
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=82, optimize=True)
    return buf.getvalue()


def parser_line(j: dict, line: str) -> None:
    s = line.strip()
    if not s:
        return
    j["log"].append(s)
    if len(j["log"]) > 800:
        j["log"] = j["log"][-600:]
    for stage, rx in STAGE_RULES:
        if rx.search(s) and j["stage"] != stage:
            j["stage"] = stage
            break
    m = re.search(r"(\d+)\s*/\s*(\d+)", s)
    if m:
        try:
            j["progress"] = min(1.0, int(m.group(1)) / max(1, int(m.group(2))))
        except Exception:
            pass
    else:
        m2 = re.search(r"^\s*(\d+)\s+(page|页)", s, re.I)
        if m2 and j.get("pages"):
            j["progress"] = max(j.get("progress", 0.0), int(m2.group(1)) / j["pages"] * 0.9)


def run_job(j: dict) -> None:
    with _sem:
        j["status"] = "running"
        j["stage"] = "等待引擎启动"
        j["started"] = now()
        j["progress"] = 0.0
        save_job(j)

        src = Path(j["src_path"])
        out = Path(j["out_path"])
        txt = Path(j["txt_path"]) if j.get("txt_path") else None

        args = ["ocrmypdf", "--deskew", "--rotate-pages",
                "--output-type", j["output_type"], "-j", str(j["jobs"]),
                "--optimize", "0", "-v", "1"]
        if j["engine"] == "rapidocr":
            args += ["--ocr-engine", "rapidocr"]
        else:
            args += ["-l", j["lang"]]
            uw = USER_WORDS
            if uw.exists():
                args += ["--user-words", str(uw)]
        if j.get("redo"):
            args += ["--redo-ocr"]
        if j.get("sidecar") and txt:
            args += ["--sidecar", str(txt)]
        if j.get("force") and out.exists():
            out.unlink()
        args += [str(src), str(out)]

        t0 = time.time()
        try:
            proc = subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                env=os.environ.copy(), cwd=str(DATA),
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                parser_line(j, line)
            code = proc.wait()
            j["duration"] = round(time.time() - t0, 1)
            if code == 0 and out.exists():
                j["status"] = "done"
                j["stage"] = "完成"
                j["progress"] = 1.0
                j["size_out"] = out.stat().st_size
                j["pages_out"] = pages_of(out)
                j["finished"] = now()
                # 自检：文本层字符数
                try:
                    pages = text_of(out)
                    j["chars"] = sum(len(p.replace(" ", "").replace("\n", "")) for p in pages)
                    j["text_ratio"] = round(j["chars"] / max(1, j["pages_out"]), 1)
                except Exception:
                    j["chars"] = 0
            elif code == 6:
                j["status"] = "skipped"
                j["stage"] = "已有文本层"
                j["error"] = "该 PDF 已含文本层，未做重复 OCR（可开启“重做文本层”后再试）"
                j["finished"] = now()
            else:
                j["status"] = "error"
                j["stage"] = "失败"
                j["error"] = f"OCRmyPDF 退出码 {code}"
                j["finished"] = now()
        except Exception as e:  # noqa: BLE001
            j["status"] = "error"
            j["error"] = f"{type(e).__name__}: {e}"
            j["finished"] = now()
        finally:
            save_job(j)


def run_api_job(j: dict) -> None:
    """PaddleOCR 官方 API（云端）：上传 → 轮询 → 下载结果 → 合成文本层 / 输出 Markdown。"""
    with _sem:
        cfg = get_config()["paddle"]
        t0 = time.time()
        j.update({"status": "running", "stage": "检查文件", "progress": 0.02,
                  "started": now(), "log": [], "error": None})
        save_job(j)

        src = Path(j["src_path"])
        out = Path(j["out_path"]) if j.get("out_path") else None
        txt = Path(j["txt_path"]) if j.get("txt_path") else None
        model = j.get("api_model") or cfg.get("model") or "PP-OCRv6"
        j["log"].append(f"[api] 引擎：PaddleOCR 官方 API  ·  模型：{model}")
        try:
            if (j.get("pages") or 0) > 100:
                raise CloudError("官方 API 单文档上限 100 页，请先拆分 PDF 再提交", "limit")

            if not j.get("redo"):
                try:
                    have = sum(len(p.strip()) for p in text_of(src))
                except Exception:
                    have = 0
                if have > 80:
                    j["status"] = "skipped"
                    j["stage"] = "已有文本层"
                    j["error"] = "该 PDF 已含文本层，未重复识别（可开启“重做文本层”后再试）"
                    j["finished"] = now()
                    j["log"].append("[api] 跳过：检测到已有文本层")
                    save_job(j)
                    return

            client = PaddleClient(cfg["base_url"], cfg["token"],
                                  cfg.get("request_timeout", 180), cfg.get("poll_timeout", 1800))
            payload = {
                "visualize": bool(cfg.get("visualize")),
                "useDocOrientationClassify": bool(cfg.get("orientation")),
                "useDocUnwarping": bool(cfg.get("unwarp")),
            }
            j["stage"] = "上传到云端"
            j["progress"] = 0.05
            save_job(j)
            job_id = client.submit_file(src, model, payload)
            j["cloud_job"] = job_id
            j["log"].append(f"[api] 云端任务已创建：{job_id}")
            j["stage"] = "云端识别中"
            save_job(j)

            def on_prog(state: str, ep: dict) -> None:
                total = ep.get("totalPages") or j.get("pages") or 0
                done = ep.get("extractedPages") or 0
                if total:
                    j["progress"] = 0.05 + 0.68 * min(1.0, done / total)
                if state == "pending":
                    j["stage"] = "云端排队"
                elif state == "running":
                    j["stage"] = f"云端识别 {done}/{total} 页" if total else "云端识别中"
                if done and j.get("cloud_progress") != done:
                    j["cloud_progress"] = done
                    j["log"].append(f"[api] 已识别 {done}/{total or '?'} 页")
                save_job(j)

            data = client.wait(job_id, on_prog)
            json_url = (data.get("resultUrl") or {}).get("jsonUrl")
            if not json_url:
                raise CloudError("云端未返回结果地址（resultUrl.jsonUrl）", "format")
            j["stage"] = "下载识别结果"
            j["progress"] = 0.75
            save_job(j)
            jsonl = client.fetch_jsonl(json_url)
            j["log"].append(f"[api] 结果已下载：{len(jsonl)} 条记录")

            if is_ocr_model(model):
                pages = parse_ocr_pages(jsonl)
                if not pages:
                    raise CloudError("云端未返回任何页面结果", "format")
                sizes = page_box_pt(src)
                overlays: dict[int, bytes] = {}
                anchor: tuple[float, float, float, float] | None = None
                for i, pg in enumerate(pages):
                    if i >= len(sizes):
                        break
                    w_pt, h_pt = sizes[i]
                    if anchor and abs(anchor[0] - w_pt) < 1 and abs(anchor[1] - h_pt) < 1:
                        img_w, img_h = anchor[2], anchor[3]
                    else:
                        sz = image_size_of(pg.get("inputImage") or pg.get("ocrImage"),
                                           timeout=cfg.get("request_timeout", 180))
                        if sz:
                            img_w, img_h = sz
                            j["log"].append(f"[api] 第 {i + 1} 页图像 {int(img_w)}×{int(img_h)} px")
                        else:      # 兜底：官方按 200 DPI 渲染页面
                            img_w, img_h = w_pt * 200 / 72, h_pt * 200 / 72
                            j["log"].append(f"[api] 第 {i + 1} 页尺寸未知，按 200 DPI 估算")
                        anchor = (w_pt, h_pt, img_w, img_h)
                    overlays[i] = build_page_overlay(w_pt, h_pt, pg["lines"], img_w, img_h)
                    j["log"].append(f"[api] 第 {i + 1}/{len(pages)} 页：{len(pg['lines'])} 行文本已生成")
                    j["progress"] = 0.75 + 0.2 * (i + 1) / max(1, len(pages))
                    save_job(j)

                j["stage"] = "写入文本层"
                save_job(j)
                if out is None:
                    raise CloudError("输出路径缺失", "format")
                merge_overlays(src, out, overlays)
                pages_text = text_of(out)
                j["text_pages"] = pages_text
                j["out_kind"] = "pdf"
                j["pages_out"] = pages_of(out)
                j["size_out"] = out.stat().st_size
                j["chars"] = sum(len(p.replace(" ", "").replace("\n", "")) for p in pages_text)
                if txt:
                    txt.write_text("\n".join(f"—— 第 {i + 1} 页 ——\n{t}" for i, t in enumerate(pages_text)),
                                   encoding="utf-8")
            else:
                md_pages = parse_md_pages(jsonl)
                if not md_pages:
                    raise CloudError("云端未返回任何解析内容", "format")
                if out is not None and out.suffix.lower() == ".md":
                    md_path = out
                else:
                    md_path = (out.with_suffix(".md") if out else OUT_DIR / "api_result.md")
                md_path.parent.mkdir(parents=True, exist_ok=True)
                md_path.write_text("\n\n".join(f"<!-- 第 {i + 1} 页 -->\n{t}" for i, t in enumerate(md_pages)),
                                   encoding="utf-8")
                if txt:
                    txt.write_text("\n\n".join(md_pages), encoding="utf-8")
                j["md_path"] = str(md_path)
                j["out_path"] = str(md_path)
                j["out_kind"] = "md"
                j["text_pages"] = md_pages
                j["pages_out"] = len(md_pages)
                j["size_out"] = md_path.stat().st_size
                j["chars"] = len("".join(md_pages).replace(" ", "").replace("\n", ""))
                j["stage"] = "已生成 Markdown"

            j["status"] = "done"
            j["stage"] = "完成"
            j["progress"] = 1.0
            j["duration"] = round(time.time() - t0, 1)
            j["finished"] = now()
            j["log"].append(f"[api] 完成，用时 {j['duration']} s")
        except CloudError as e:
            j["status"] = "error"
            j["stage"] = "失败"
            j["error"] = str(e)
            j["duration"] = round(time.time() - t0, 1)
            j["finished"] = now()
            j["log"].append(f"[api] 失败（{e.kind}）：{e}")
        except Exception as e:  # noqa: BLE001
            j["status"] = "error"
            j["stage"] = "失败"
            j["error"] = f"{type(e).__name__}: {e}"
            j["duration"] = round(time.time() - t0, 1)
            j["finished"] = now()
            j["log"].append(f"[api] 异常：{type(e).__name__}: {e}")
        finally:
            save_job(j)


app = FastAPI(title="Scanned-PDF OCR Studio", docs_url=None, redoc_url=None)


@app.middleware("http")
async def _no_cache_ui(request, call_next):
    """Serve UI assets with revalidation so a code update never shows stale CSS/JS."""
    resp = await call_next(request)
    p = request.url.path
    if p == "/" or p.startswith("/static"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.middleware("http")
async def _no_cache_ui(request, call_next):
    """界面文件（HTML/JS/CSS）一律要求浏览器回源校验，避免改了前端看到旧样式。"""
    resp = await call_next(request)
    p = request.url.path
    if p == "/" or p.startswith("/static"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse((STATIC / "index.html").read_text(encoding="utf-8"))


@app.get("/api/status")
def status() -> dict[str, Any]:
    def ver(cmd: list[str]) -> str:
        try:
            o = subprocess.run(cmd, capture_output=True, text=True, timeout=25,
                               encoding="utf-8", errors="replace")
            return (o.stdout or o.stderr).strip().splitlines()[0][:80]
        except Exception:
            return "未安装"

    done = [j for j in _jobs.values() if j["status"] == "done"]
    return {
        "server": "ok",
        "versions": {
            "ocrmypdf": ver(["ocrmypdf", "--version"]),
            "tesseract": ver(["tesseract", "--version"]),
            "ghostscript": ver(["gs", "--version"]),
            "qpdf": ver(["qpdf", "--version"]),
        },
        "queue": {"running": sum(1 for j in _jobs.values() if j["status"] == "running"),
                  "limit": MAX_CONCURRENT},
        "stats": {
            "total": len(_jobs),
            "done": len(done),
            "error": sum(1 for j in _jobs.values() if j["status"] == "error"),
            "pages": sum(j.get("pages_out") or 0 for j in done),
            "chars": sum(j.get("chars") or 0 for j in done),
        },
        "out_dir": str(OUT_DIR),
        "engine_default": "rapidocr",
        "api": {
            "configured": bool(get_config()["paddle"].get("token")),
            "model": get_config()["paddle"].get("model"),
        },
    }


def _cfg_public() -> dict:
    p = get_config()["paddle"]
    return {
        "base_url": p.get("base_url", CLOUD_BASE),
        "model": p.get("model", "PP-OCRv6"),
        "orientation": bool(p.get("orientation")),
        "unwarp": bool(p.get("unwarp")),
        "visualize": bool(p.get("visualize")),
        "request_timeout": p.get("request_timeout", 180),
        "poll_timeout": p.get("poll_timeout", 1800),
        "has_token": bool(p.get("token")),
        "token_masked": mask_token(p.get("token", "")),
    }


@app.get("/api/config")
def read_config() -> dict:
    return {
        "paddle": _cfg_public(),
        "models": MODEL_CATALOG,
        "default_base_url": CLOUD_BASE,
        "console_url": "https://aistudio.baidu.com/paddleocr",
        "configured": bool(get_config()["paddle"].get("token")),
    }


@app.put("/api/config")
def write_config(payload: dict) -> dict:
    cfg = get_config()
    p = cfg["paddle"]
    if isinstance(payload.get("base_url"), str) and payload["base_url"].strip():
        p["base_url"] = payload["base_url"].strip().rstrip("/")
    if isinstance(payload.get("model"), str) and payload["model"].strip():
        p["model"] = payload["model"].strip()
    for k in ("orientation", "unwarp", "visualize"):
        if k in payload:
            p[k] = bool(payload[k])
    for k, lo, hi in (("request_timeout", 30, 900), ("poll_timeout", 60, 7200)):
        if k in payload:
            try:
                p[k] = max(lo, min(hi, int(float(payload[k]))))
            except (TypeError, ValueError):
                pass
    if payload.get("clear_token"):
        p["token"] = ""
    tok = (payload.get("token") or "").strip()
    if tok:
        p["token"] = tok
    save_config(cfg)
    return _cfg_public()


@app.post("/api/config/test")
def test_config() -> dict:
    p = get_config()["paddle"]
    t0 = time.time()
    try:
        client = PaddleClient(p.get("base_url", CLOUD_BASE), p.get("token", ""), timeout=30, poll_timeout=60)
        msg = client.probe()
        return {"ok": True, "message": msg, "latency": round(time.time() - t0, 2),
                "model": p.get("model")}
    except CloudError as e:
        return {"ok": False, "message": str(e), "kind": e.kind,
                "latency": round(time.time() - t0, 2)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "message": f"{type(e).__name__}: {e}", "kind": "error"}


@app.post("/api/jobs")
async def create_job(
    file: UploadFile = File(...),
    engine: str = Form("rapidocr"),
    output_type: str = Form("pdfa"),
    lang: str = Form("chi_sim+eng"),
    jobs: int = Form(2),
    sidecar: bool = Form(False),
    redo: bool = Form(False),
    force: bool = Form(False),
    api_model: str = Form(""),
) -> dict[str, Any]:
    name = Path(file.filename or "input.pdf").name
    if not name.lower().endswith(".pdf"):
        raise HTTPException(400, "只支持 PDF 文件")
    if engine == "api":
        cfg = get_config()["paddle"]
        if not cfg.get("token"):
            raise HTTPException(400, "尚未配置 PaddleOCR 访问令牌，请先在右上角「设置」里填写并保存")
        model = api_model or cfg.get("model") or "PP-OCRv6"
        if model not in cloud_api.MODEL_TASK:
            raise HTTPException(400, f"未知的云端模型：{model}")
    else:
        model = ""
    jid = uuid.uuid4().hex[:12]
    src = UPL_DIR / f"{jid}_{name}"
    with src.open("wb") as fh:
        shutil.copyfileobj(file.file, fh)
    if src.stat().st_size == 0:
        src.unlink(missing_ok=True)
        raise HTTPException(400, "文件为空")

    stem = Path(name).stem
    suffix = ".md" if (engine == "api" and model in DOC_MODELS) else ".pdf"
    out = OUT_DIR / f"{stem}_ocr{suffix}"
    if out.exists():                       # 同名不覆盖历史结果，加短标识区分
        out = OUT_DIR / f"{stem}_{jid[:4]}_ocr{suffix}"
    txt = (OUT_DIR / (out.stem + ".txt")) if sidecar else None

    j = {
        "id": jid, "name": name, "status": "queued", "stage": "排队中",
        "engine": engine, "output_type": output_type, "lang": lang,
        "jobs": max(1, min(4, int(jobs))), "sidecar": sidecar, "redo": redo, "force": force,
        "api_model": model, "out_kind": "md" if suffix == ".md" else "pdf",
        "src_path": str(src), "out_path": str(out), "txt_path": str(txt) if txt else None,
        "created": now(), "progress": 0.0, "log": [], "pages": pages_of(src),
        "size_in": src.stat().st_size, "chars": 0,
    }
    with _lock:
        _jobs[jid] = j
    save_job(j)
    target = run_api_job if engine == "api" else run_job
    threading.Thread(target=target, args=(j,), daemon=True).start()
    return j


@app.get("/api/jobs")
def list_jobs() -> list[dict]:
    with _lock:
        items = sorted(_jobs.values(), key=lambda x: x["created"], reverse=True)
    return [strip(j) for j in items]


def strip(j: dict) -> dict:
    d = {k: v for k, v in j.items() if k != "log"}
    d["log_tail"] = j["log"][-6:]
    return d


@app.get("/api/jobs/{jid}")
def get_job(jid: str) -> dict:
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    d = strip(j)
    d["log"] = j["log"][-300:]
    return d


@app.delete("/api/jobs/{jid}")
def delete_job(jid: str) -> dict:
    j = _jobs.pop(jid, None)
    if not j:
        raise HTTPException(404, "任务不存在")
    if j["status"] in ("running", "queued"):
        raise HTTPException(409, "任务正在执行，无法删除")
    (JOBS_DIR / f"{jid}.json").unlink(missing_ok=True)
    Path(j["src_path"]).unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/jobs/{jid}/retry")
def retry_job(jid: str) -> dict:
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    j.update({"status": "queued", "stage": "排队中", "progress": 0.0,
              "error": None, "log": [], "duration": None, "finished": None,
              "cloud_progress": None})
    save_job(j)
    target = run_api_job if j.get("engine") == "api" else run_job
    threading.Thread(target=target, args=(j,), daemon=True).start()
    return strip(j)


def job_pages_text(j: dict) -> list[str]:
    """优先用任务里已存的分页文本，其次从输出 PDF 抽取。"""
    tp = j.get("text_pages")
    if tp:
        return [str(t or "") for t in tp]
    p = Path(j.get("out_path") or "")
    if not p.exists():
        raise HTTPException(409, "尚无输出文件")
    if p.suffix.lower() != ".pdf":
        raise HTTPException(409, "该任务输出为 Markdown，文本已内嵌")
    return text_of(p)


@app.get("/api/jobs/{jid}/text")
def job_text(jid: str) -> dict:
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    pages = job_pages_text(j)
    return {"pages": [{"page": i + 1, "text": t} for i, t in enumerate(pages)],
            "chars": sum(len(t.replace(" ", "").replace("\n", "")) for t in pages),
            "kind": j.get("out_kind", "pdf")}


@app.post("/api/jobs/{jid}/search")
async def job_search(jid: str, payload: dict) -> dict:
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    kws = [str(k).strip() for k in (payload.get("keywords") or []) if str(k).strip()][:20]
    if not kws:
        raise HTTPException(400, "请至少输入一个关键词")
    pages = job_pages_text(j)
    joined = "\n".join(pages)
    squash = joined.replace(" ", "").replace("\u3000", "")
    results = []
    for k in kws:
        n = joined.count(k)
        ns = squash.count(k.replace(" ", ""))
        hit = n > 0 or ns > 0
        pgs = [i + 1 for i, t in enumerate(pages)
               if k in t or k.replace(" ", "") in t.replace(" ", "")]
        ctx = ""
        idx = joined.find(k)
        if idx >= 0:
            ctx = joined[max(0, idx - 30): idx + len(k) + 30].replace("\n", " ")
        results.append({"keyword": k, "hit": hit, "count": max(n, ns),
                        "pages": pgs, "context": ctx})
    hit_n = sum(1 for r in results if r["hit"])
    return {"results": results, "hit": hit_n, "total": len(kws),
            "rate": round(hit_n / len(kws) * 100, 1)}


@app.get("/api/jobs/{jid}/thumb")
def job_thumb(jid: str, page: int = 0, kind: str = "ocr", w: int = 900):
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    path = Path(j["out_path"] if kind == "ocr" else j["src_path"])
    if kind == "ocr" and path.suffix.lower() != ".pdf":
        raise HTTPException(404, "该任务输出为 Markdown，无页面渲染结果")
    if not path.exists():
        raise HTTPException(404, "文件不存在")
    key = (jid, page, kind + str(w))
    if key not in _thumb_cache:
        _thumb_cache[key] = render_thumb(path, page, w)
        if len(_thumb_cache) > 60:
            _thumb_cache.pop(next(iter(_thumb_cache)))
    return Response(_thumb_cache[key], media_type="image/jpeg")


@app.get("/api/jobs/{jid}/download")
def job_download(jid: str, kind: str = "pdf"):
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    if kind == "txt":
        p = Path(j["txt_path"] or "")
        name = f"{Path(j['name']).stem}.txt"
    elif kind == "md":
        p = Path(j.get("md_path") or j["out_path"])
        name = p.name
    else:
        p = Path(j["out_path"])
        name = Path(j["out_path"]).name
    if not p.exists():
        raise HTTPException(404, "文件尚未生成")
    return FileResponse(str(p), filename=name, media_type="application/octet-stream")


@app.post("/api/open-output")
def open_output() -> dict:
    try:
        subprocess.Popen(["explorer", str(OUT_DIR)])
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}


@app.get("/favicon.ico")
def favicon():
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
           '<rect width="32" height="32" rx="8" fill="#111a35"/>'
           '<path d="M9 8h10l4 4v12H9z" fill="#22d3ee"/>'
           '<rect x="12" y="18" width="9" height="2" fill="#0b1020"/>'
           '<rect x="12" y="14" width="9" height="2" fill="#0b1020"/></svg>')
    return Response(svg, media_type="image/svg+xml")


load_jobs()
app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("OCRUI_PORT", "8848"))
    print(f"OCR 工作台已启动： http://127.0.0.1:{port}")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
