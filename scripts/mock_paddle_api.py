"""PaddleOCR 官方 API 的本地模拟服务 —— 仅用于链路自测（不联网、不耗额度）

行为尽量贴近真实协议：
  POST /api/v2/ocr/jobs            multipart: model / optionalPayload / file
  GET  /api/v2/ocr/jobs/{id}       data.state / extractProgress / resultUrl.jsonUrl
  GET  /results/{id}.jsonl         每行 {result:{ocrResults:[{prunedResult,...}]}}
  GET  /img/{id}/{i}.png           页面图（客户端用它换算坐标）
识别由本机 Tesseract（TSV 词框）完成，因此结果可以当真值来验证文本层。

启动：env\\python.exe mock_paddle_api.py   → 127.0.0.1:8850
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse

BASE = Path(os.environ.get("OCRUI_ROOT") or Path(__file__).resolve().parent.parent)
ENV = BASE / "env"
os.environ["PATH"] = os.pathsep.join([str(ENV), str(ENV / "Library" / "bin"),
                                      str(ENV / "Scripts"), os.environ.get("PATH", "")])
os.environ["TESSDATA_PREFIX"] = str(ENV / "share" / "tessdata")

WORK = Path(tempfile.gettempdir()) / "mock_paddleapi"
WORK.mkdir(parents=True, exist_ok=True)

app = FastAPI()
JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
PORT = int(os.environ.get("MOCK_PORT", "8850"))
HOST = f"http://127.0.0.1:{PORT}"

VALID_TOKENS = {"mock-token", "test"}


def render_pages(pdf: Path, jid: str) -> list[Path]:
    import pypdfium2 as pdfium

    out: list[Path] = []
    doc = pdfium.PdfDocument(str(pdf))
    for i in range(len(doc)):
        pil = doc[i].render(scale=200 / 72).to_pil().convert("RGB")
        p = WORK / f"{jid}_{i}.png"
        pil.save(p)
        out.append(p)
    return out


def tsv_lines(png: Path) -> tuple[list[str], list[list[float]], tuple[int, int]]:
    """用 Tesseract 的 TSV 拿到行级文本与像素框。"""
    from PIL import Image

    with Image.open(png) as im:
        w, h = im.size
    stem = png.with_suffix("")
    args = ["tesseract", str(png), str(stem), "-l", "chi_sim+eng", "tsv"]
    subprocess.run(args, capture_output=True, timeout=300,
                   encoding="utf-8", errors="replace")
    tsv = Path(str(stem) + ".tsv")
    rows = tsv.read_text(encoding="utf-8", errors="replace").splitlines()
    header = rows[0].split("\t")
    idx = {k: i for i, k in enumerate(header)}
    buckets: dict[tuple[str, str, str], dict] = {}
    for line in rows[1:]:
        cells = line.split("\t")
        if len(cells) < len(header):
            continue
        if cells[idx["level"]] != "5":
            continue
        text = cells[idx["text"]].strip()
        if not text:
            continue
        key = (cells[idx["block_num"]], cells[idx["par_num"]], cells[idx["line_num"]])
        b = buckets.setdefault(key, {"texts": [], "x1": 1e9, "y1": 1e9, "x2": 0, "y2": 0})
        b["texts"].append(text)
        x, y = int(cells[idx["left"]]), int(cells[idx["top"]])
        ww, hh = int(cells[idx["width"]]), int(cells[idx["height"]])
        b["x1"] = min(b["x1"], x); b["y1"] = min(b["y1"], y)
        b["x2"] = max(b["x2"], x + ww); b["y2"] = max(b["y2"], y + hh)
    texts, boxes = [], []
    for b in buckets.values():
        texts.append(" ".join(b["texts"]))
        boxes.append([b["x1"], b["y1"], b["x2"], b["y2"]])
    return texts, boxes, (w, h)


def process(jid: str, pdf: Path, model: str) -> None:
    job = JOBS[jid]
    job["state"] = "running"
    try:
        pngs = render_pages(pdf, jid)
        job["total"] = len(pngs)
        pages = []
        for i, png in enumerate(pngs):
            texts, boxes, (w, h) = tsv_lines(png)
            pages.append({
                "texts": texts, "boxes": boxes, "w": w, "h": h,
                "imgUrl": f"{HOST}/img/{jid}/{i}.png",
            })
            job["done"] = i + 1
            time.sleep(0.4)
        if model.startswith("PP-OCR"):
            items = [{
                "prunedResult": {"rec_texts": p["texts"], "rec_boxes": p["boxes"],
                                 "rec_scores": [0.98] * len(p["texts"])},
                "inputImage": p["imgUrl"],
                "ocrImage": p["imgUrl"],
            } for p in pages]
            payload = {"result": {"dataInfo": {"pages": len(pages)}, "ocrResults": items}}
        else:
            md = []
            for p in pages:
                body = "\n".join(p["texts"])
                md.append({"markdown": {"text": f"# 第 {pages.index(p) + 1} 页\n\n{body}"},
                           "inputImage": p["imgUrl"]})
            payload = {"result": {"dataInfo": {"pages": len(pages)}, "layoutParsingResults": md}}
        (WORK / f"{jid}.jsonl").write_text(json.dumps(payload, ensure_ascii=False) + "\n",
                                           encoding="utf-8")
        job["state"] = "done"
    except Exception as e:  # noqa: BLE001
        job["state"] = "failed"
        job["error"] = f"{type(e).__name__}: {e}"


@app.post("/api/v2/ocr/jobs")
async def submit(model: str = Form("PP-OCRv6"), optionalPayload: str = Form("{}"),
                 file: UploadFile = File(...),
                 authorization: str = Header(default="")):
    token = authorization.replace("Bearer", "").strip()
    if not authorization or token not in VALID_TOKENS:
        raise HTTPException(401, detail="Unauthorized")
    jid = uuid.uuid4().hex[:10]
    pdf = WORK / f"{jid}.pdf"
    pdf.write_bytes(await file.read())
    JOBS[jid] = {"state": "pending", "total": 0, "done": 0, "error": None}
    threading.Thread(target=process, args=(jid, pdf, model), daemon=True).start()
    return {"code": 0, "msg": "Success", "data": {"jobId": jid}}


@app.get("/api/v2/ocr/jobs/{jid}")
def status(jid: str, authorization: str = Header(default="")):
    token = authorization.replace("Bearer", "").strip()
    if token not in VALID_TOKENS:
        return JSONResponse({"code": 401, "msg": "Unauthorized"}, status_code=401)
    job = JOBS.get(jid)
    if not job:
        return JSONResponse({"code": 404, "msg": "job not found"}, status_code=404)
    data: dict = {"state": job["state"],
                  "extractProgress": {"totalPages": job["total"], "extractedPages": job["done"]}}
    if job["state"] == "done":
        data["resultUrl"] = {"jsonUrl": f"{HOST}/results/{jid}.jsonl"}
    if job["state"] == "failed":
        data["errorMsg"] = job.get("error") or "failed"
    return {"code": 0, "msg": "Success", "data": data}


@app.get("/results/{jid}.jsonl")
def result_jsonl(jid: str):
    p = WORK / f"{jid}.jsonl"
    if not p.exists():
        raise HTTPException(404, "not ready")
    return FileResponse(str(p), media_type="application/jsonl")


@app.get("/img/{jid}/{idx}.png")
def img(jid: str, idx: int):
    p = WORK / f"{jid}_{idx}.png"
    if not p.exists():
        raise HTTPException(404, "no image")
    return FileResponse(str(p), media_type="image/png")


if __name__ == "__main__":
    import uvicorn
    print(f"mock paddleocr api on {HOST}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
