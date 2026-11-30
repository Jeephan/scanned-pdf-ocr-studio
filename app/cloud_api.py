"""PaddleOCR 官方 API（托管服务）接入层 —— 云端 OCR / 文档解析

协议依据官方 SDK（paddleocr 3.7 的 _api_client）：
  POST {base}/api/v2/ocr/jobs         multipart: model / optionalPayload / file
  GET  {base}/api/v2/ocr/jobs/{id}    -> data.state / extractProgress / resultUrl.jsonUrl
  GET  jsonUrl(JSONL)                 -> {result:{ocrResults:[{prunedResult,...}]}}
令牌：AI Studio / paddleocr.com 取得的 Access Token，按 Bearer 传递。
"""
from __future__ import annotations

import io
import json
import os
import time
from pathlib import Path
from typing import Any, Callable

import requests

DEFAULT_BASE = "https://paddleocr.aistudio-app.com"
JOBS_PATH = "/api/v2/ocr/jobs"

OCR_MODELS = {"PP-OCRv6", "PP-OCRv5", "PP-OCRv5-latin"}
DOC_MODELS = {"PP-StructureV3", "PaddleOCR-VL", "PaddleOCR-VL-1.5", "PaddleOCR-VL-1.6"}

MODEL_CATALOG: list[dict[str, str]] = [
    {"id": "PP-OCRv6", "task": "ocr", "label": "PP-OCRv6（最新·推荐）",
     "note": "最新一代 OCR 产线，中英混排、数字编号最稳；输出可搜索文本层 PDF"},
    {"id": "PP-OCRv5", "task": "ocr", "label": "PP-OCRv5",
     "note": "上一代主力 OCR，稳定；输出可搜索文本层 PDF"},
    {"id": "PP-OCRv5-latin", "task": "ocr", "label": "PP-OCRv5-latin（拉丁语系）",
     "note": "英文 / 欧洲语言专用；输出可搜索文本层 PDF"},
    {"id": "PaddleOCR-VL-1.6", "task": "doc", "label": "PaddleOCR-VL-1.6（最新·文档解析）",
     "note": "2026-05 发布，OmniDocBench v1.6 达 96.3%；输出 Markdown（含表格/公式/印章）"},
    {"id": "PaddleOCR-VL-1.5", "task": "doc", "label": "PaddleOCR-VL-1.5",
     "note": "支持异形框定位、印章识别；输出 Markdown"},
    {"id": "PaddleOCR-VL", "task": "doc", "label": "PaddleOCR-VL（初代）",
     "note": "基础版面解析；输出 Markdown"},
    {"id": "PP-StructureV3", "task": "doc", "label": "PP-StructureV3",
     "note": "版面分析 + 表格 / 公式 / 图表；输出 Markdown"},
]

MODEL_LABEL = {m["id"]: m["label"].split("（")[0] for m in MODEL_CATALOG}
MODEL_TASK = {m["id"]: m["task"] for m in MODEL_CATALOG}


class CloudError(Exception):
    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


def is_ocr_model(model: str) -> bool:
    return model in OCR_MODELS


class PaddleClient:
    def __init__(self, base_url: str, token: str, timeout: float = 180.0,
                 poll_timeout: float = 1800.0):
        if not token:
            raise CloudError("尚未配置 PaddleOCR 访问令牌，请先在「设置」里填写", "auth")
        self.base = (base_url or DEFAULT_BASE).rstrip("/")
        self.jobs_url = f"{self.base}{JOBS_PATH}"
        self.timeout = float(timeout)
        self.poll_timeout = float(poll_timeout)
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Bearer {token}"

    # ---------- 基础请求 ----------
    def _unwrap(self, r: requests.Response) -> dict:
        if r.status_code in (401, 403):
            raise CloudError("访问令牌无效或无权限（请到 paddleocr.com / AI Studio 重新获取）", "auth")
        if r.status_code == 429:
            raise CloudError("触发官方限流（免费额度或并发已满），请稍后再试", "rate")
        try:
            body = r.json()
        except ValueError:
            body = {}
        if r.status_code >= 400:
            msg = body.get("msg") or body.get("errorMsg") or body.get("message") or f"HTTP {r.status_code}"
            raise CloudError(f"官方 API 返回错误：{msg}（HTTP {r.status_code}）", "api")
        code = body.get("code", 0)
        if code not in (0, None):
            raise CloudError(f"官方 API 返回错误：{body.get('msg') or code}", "api")
        data = body.get("data")
        if not isinstance(data, dict):
            raise CloudError("官方 API 响应缺少 data 字段", "format")
        return data

    def probe(self) -> str:
        """不发任务、不耗额度的连通性/令牌校验：查询一个不存在的任务。"""
        try:
            r = self.s.get(f"{self.jobs_url}/00000000-0000-0000-0000-000000000000",
                           timeout=15)
        except requests.Timeout:
            raise CloudError("连接超时，请检查网络或服务地址", "net")
        except requests.ConnectionError as e:
            raise CloudError(f"无法连接服务地址：{e}", "net")
        if r.status_code in (401, 403):
            raise CloudError("令牌无效（401），请核对 Access Token", "auth")
        return "令牌有效，服务可达"

    def submit_file(self, path: Path, model: str, payload: dict) -> str:
        data = {"model": model, "optionalPayload": json.dumps(payload, ensure_ascii=False)}
        try:
            with path.open("rb") as fh:
                r = self.s.post(self.jobs_url, data=data,
                                files={"file": (path.name, fh, "application/pdf")},
                                timeout=self.timeout)
        except requests.Timeout:
            raise CloudError("上传超时，请调大设置里的请求超时", "net")
        except requests.ConnectionError as e:
            raise CloudError(f"上传失败，网络不可达：{e}", "net")
        return self._unwrap(r).get("jobId", "")

    def status(self, job_id: str) -> dict:
        r = self.s.get(f"{self.jobs_url}/{job_id}", timeout=self.timeout)
        return self._unwrap(r)

    def fetch_jsonl(self, url: str) -> list[dict]:
        r = requests.get(url, timeout=self.timeout)
        r.raise_for_status()
        out: list[dict] = []
        for line in r.text.splitlines():
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
        return out

    def wait(self, job_id: str,
             on_progress: Callable[[str, dict], None] | None = None) -> dict:
        interval, deadline = 3.0, time.monotonic() + self.poll_timeout
        while True:
            data = self.status(job_id)
            state = data.get("state", "")
            ep = data.get("extractProgress") or {}
            if on_progress:
                on_progress(state, ep if isinstance(ep, dict) else {})
            if state == "done":
                return data
            if state == "failed":
                raise CloudError(f"云端识别失败：{data.get('errorMsg') or '未知原因'}", "job")
            if time.monotonic() > deadline:
                raise CloudError("等待云端结果超时，可在设置里调大「轮询总超时」", "timeout")
            time.sleep(min(interval, max(0.5, deadline - time.monotonic())))
            interval = min(interval * 1.5, 15.0)


# ---------- 结果解析 ----------
def parse_ocr_pages(jsonl: list[dict]) -> list[dict]:
    pages: list[dict] = []
    for line in jsonl:
        res = line.get("result") or {}
        for item in res.get("ocrResults") or []:
            pruned = item.get("prunedResult")
            if isinstance(pruned, str):
                try:
                    pruned = json.loads(pruned)
                except ValueError:
                    pruned = {}
            pages.append({
                "lines": lines_of(pruned or {}),
                "ocrImage": item.get("ocrImage"),
                "inputImage": item.get("inputImage"),
            })
    return pages


def parse_md_pages(jsonl: list[dict]) -> list[str]:
    out: list[str] = []
    for line in jsonl:
        res = line.get("result") or {}
        for item in res.get("layoutParsingResults") or []:
            md = (item.get("markdown") or {}).get("text") or ""
            out.append(md)
    return out


def lines_of(pruned: dict) -> list[list[Any]]:
    """返回 [[文本, [x1,y1,x2,y2]], ...]，坐标为页面图像的像素值。"""
    texts = pruned.get("rec_texts") or []
    boxes = pruned.get("rec_boxes")
    ok = isinstance(boxes, list) and boxes and isinstance(boxes[0], (list, tuple)) \
        and len(boxes[0]) == 4 and all(isinstance(v, (int, float)) for v in boxes[0])
    if not ok:
        polys = pruned.get("rec_polys") or pruned.get("dt_polys") or []
        boxes = []
        for p in polys:
            try:
                xs = [float(pt[0]) for pt in p]
                ys = [float(pt[1]) for pt in p]
            except Exception:
                continue
            boxes.append([min(xs), min(ys), max(xs), max(ys)])
    n = min(len(texts), len(boxes))
    return [["" if texts[i] is None else str(texts[i]),
             [float(v) for v in boxes[i][:4]]] for i in range(n)]


# ---------- 文本层合成 ----------
_FONT_NAME: str | None = None
_FONT_ERR: str | None = None


def _font_candidates() -> list[tuple[str, str, int | None]]:
    """按“体积小、成功率高”的顺序列出候选中文字体（含环境变量与自带字体目录）。"""
    win = Path(r"C:\Windows\Fonts")
    cands: list[tuple[str, str, int | None]] = []
    env = os.environ.get("OCRUI_FONT")
    if env:
        cands.append(("OCR-env", env, 0 if env.lower().endswith(".ttc") else None))
    # 扫描自带字体目录（repo/assets/fonts、data/fonts），支持用户自己塞一个 Noto/思源
    for d in (Path(os.environ.get("OCRUI_ASSETS", Path(__file__).parent / "assets")) / "fonts",
              Path(os.environ.get("OCRUI_DATA", "")) / "fonts" if os.environ.get("OCRUI_DATA") else None):
        if d and d.is_dir():
            for f in sorted(d.glob("*")):
                if f.suffix.lower() in (".ttf", ".otf", ".ttc"):
                    cands.append((f"OCR-{f.stem}", str(f), 0 if f.suffix.lower() == ".ttc" else None))
    cands += [
        ("OCR-simhei", str(win / "simhei.ttf"), None),
        ("OCR-msyh", str(win / "msyh.ttc"), 0),
        ("OCR-simsun", str(win / "simsun.ttc"), 0),
        ("OCR-deng", str(win / "Deng.ttf"), None),
        ("OCR-msjh", str(win / "msjh.ttc"), 0),
        ("OCR-simsun-b", str(win / "simsun.ttc"), 1),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
        ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", 0),
        ("/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc", "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc", 0),
    ]
    return [(n, p, i) for (n, p, i) in cands if p and Path(p).exists()]


def register_font() -> str | None:
    """注册一个含中文的 TrueType 字体。失败时**不缓存失败结果**（下次自动重试），并记下原因。"""
    global _FONT_NAME, _FONT_ERR
    if _FONT_NAME:
        return _FONT_NAME
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    errs: list[str] = []
    for name, path, idx in _font_candidates():
        try:
            pdfmetrics.registerFont(TTFont(name, path) if idx is None
                                    else TTFont(name, path, subfontIndex=idx))
            _FONT_NAME, _FONT_ERR = name, None
            return name
        except Exception as e:                       # noqa: BLE001
            errs.append(f"{Path(path).name}: {type(e).__name__}: {e}")
    _FONT_ERR = "；".join(errs[-3:]) or "未找到任何中文字体文件"
    return None



def build_page_overlay(w_pt: float, h_pt: float, lines: list[list[Any]],
                       img_w: float, img_h: float) -> bytes:
    """把一页的识别结果画成“不可见文字层”（Tr 3），尺寸与页面一致。"""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfgen import canvas

    font = register_font()
    if not font:
        raise CloudError(f"系统缺少可用中文字体，无法写入文本层（{_FONT_ERR or '未找到字体文件'}）", "font")

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(w_pt, h_pt))
    sx, sy = w_pt / max(1.0, img_w), h_pt / max(1.0, img_h)
    for text, box in lines:
        t = (text or "").strip()
        if not t:
            continue
        x1, y1, x2, y2 = box
        box_w = max(1.0, (x2 - x1) * sx)
        box_h = max(1.0, (y2 - y1) * sy)
        w1 = pdfmetrics.stringWidth(t, font, 1) or 0.0
        size = box_h * 0.9
        if w1 > 0:
            size = min(size, box_w / w1 * 0.99)
        size = max(2.0, min(size, 200.0))
        to = c.beginText()
        to.setTextRenderMode(3)           # 3 = 不可见（不覆盖底图）
        to.setFont(font, size)
        to.setTextOrigin(x1 * sx, max(0.0, h_pt - y2 * sy + size * 0.2))
        to.textLine(t)
        c.drawText(to)
    c.showPage()
    c.save()
    return buf.getvalue()


def merge_overlays(src: Path, out: Path, overlays: dict[int, bytes]) -> None:
    import pikepdf

    with pikepdf.open(src) as pdf:
        for idx, data in overlays.items():
            if idx >= len(pdf.pages):
                continue
            with pikepdf.open(io.BytesIO(data)) as ov:
                pdf.pages[idx].add_overlay(ov.pages[0])
        pdf.save(out)


def page_box_pt(src: Path) -> list[tuple[float, float]]:
    import pikepdf

    sizes: list[tuple[float, float]] = []
    with pikepdf.open(src) as pdf:
        for page in pdf.pages:
            mb = page.MediaBox
            sizes.append((float(mb[2]) - float(mb[0]), float(mb[3]) - float(mb[1])))
    return sizes


def image_size_of(url: str | None, timeout: float = 30.0) -> tuple[float, float] | None:
    """下载云端返回的页面图像，读其像素尺寸（用于把识别框换算到 PDF 坐标）。"""
    if not url:
        return None
    try:
        r = requests.get(url, timeout=timeout)
        r.raise_for_status()
        from PIL import Image
        with Image.open(io.BytesIO(r.content)) as im:
            return float(im.size[0]), float(im.size[1])
    except Exception:
        return None
