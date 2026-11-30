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

def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "") or default))
    except (TypeError, ValueError):
        return default


# 队列并发（同时处理的文件数）；任务线程数（单个 ocrmypdf 的 -j）
MAX_CONCURRENT = _env_int("OCRUI_MAX_CONCURRENT", 10)
MAX_JOB_THREADS = _env_int("OCRUI_JOB_THREADS", 4)
MEM_PER_JOB_MB = _env_int("OCRUI_MEM_PER_JOB", 380)     # 单任务经验峰值
MIN_FREE_MB = _env_int("OCRUI_MIN_FREE_MB", 180)        # 留给系统/前端的余量
MEM_WAIT_TIMEOUT = _env_int("OCRUI_MEM_WAIT", 240)      # 等内存的上限（秒）
CLOUD_MAX_PAGES = _env_int("OCRUI_API_MAX_PAGES", 100)  # 官方单文档页数上限
CLOUD_CHUNK_PAGES = _env_int("OCRUI_API_CHUNK", 90)     # 超限时每卷页数（留 10 页余量）
API_CONCURRENT = _env_int("OCRUI_API_CONCURRENT", 1)    # 同时向官方 API 提交的任务数（官方按令牌限并发，>1 会 400 队列满）
API_RETRY_WAIT = _env_int("OCRUI_API_RETRY_WAIT", 30)   # 被“队列已满”拒绝后的首次退避秒数

_sem = threading.Semaphore(MAX_CONCURRENT)
_api_sem = threading.Semaphore(API_CONCURRENT)
_jobs: dict[str, dict] = {}
_lock = threading.Lock()
_thumb_cache: dict[tuple[str, int, str], bytes] = {}
_ver_cache: dict[str, str] = {}
_ver_ts: float = 0.0


def avail_mb() -> int | None:
    """当前可用物理内存（MB，含 standby），取不到时返回 None。"""
    try:
        if sys.platform == "win32":
            import ctypes

            class _MemStat(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            m = _MemStat()
            m.dwLength = ctypes.sizeof(_MemStat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return int(m.ullAvailPhys // 1048576)
            return None
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
    except Exception:
        return None
    return None


def wait_for_memory(j: dict) -> None:
    """并发闸门：已有任务在跑、且可用内存不足以再挤一个任务时先排队，避免整机被 OCR 拖死。"""
    others = sum(1 for x in _jobs.values() if x is not j and x.get("status") == "running")
    if others == 0:                     # 第一个任务永远放行，保证队列不会整体卡住
        return
    need = MEM_PER_JOB_MB
    t0 = time.time()
    warned = False
    while True:
        free = avail_mb()
        if free is None or free - MIN_FREE_MB >= need:
            if warned:
                j["log"].append(f"[mem] 内存已恢复（可用 {free} MB），继续执行")
                j.pop("mem_wait", None)
                save_job(j)
            return
        if time.time() - t0 > MEM_WAIT_TIMEOUT:
            j["log"].append(f"[mem] 等待 {MEM_WAIT_TIMEOUT}s 仍只有 {free} MB 可用，强行开始（可能变慢）")
            j.pop("mem_wait", None)
            save_job(j)
            return
        if not warned or time.time() - t0 > 30:
            t0 = time.time() if warned else t0
            warned = True
            j["status"] = "queued"
            j["mem_wait"] = True
            j["stage"] = f"等待内存（可用 {free} MB / 需 {need} MB）"
            save_job(j)
            j["log"].append(f"[mem] 可用内存 {free} MB 不足，稍后重试")
        time.sleep(5)


# ---- 失败原因归类：把 ocrmypdf/引擎的报错翻译成一句人话 + 一条建议 ----
_ERR_RULES: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r"password|encrypted|is encrypted|security handler", re.I),
     "PDF 有密码保护，引擎无法读取", "先用阅读器或 PDF 工具取消加密（另存为副本），再重新拖入。"),
    (re.compile(r"not a valid PDF|startxref|Syntax Error|Data format error|damaged|damage|repair", re.I),
     "PDF 文件结构损坏", "用 Acrobat/WPS 打开后“另存为”一份新 PDF 再试；原件已损坏则无法补文本层。"),
    (re.compile(r"Permission denied|being used by another process|Errno 13|另一个程序正在使用", re.I),
     "输出文件被别的程序占用", "关掉正在打开该 PDF 的阅读器，或关掉资源管理器的预览窗格，再重跑。"),
    (re.compile(r"No such file|FileNotFound|cannot find the file|找不到指定的", re.I),
     "输入文件已不在原路径", "原始文件可能被移动/删除，请重新上传一次。"),
    (re.compile(r"Ghostscript|gs\b.*(fail|error)|PDF/A.*(fail|error)|pdfa", re.I),
     "PDF/A 归档转换失败（Ghostscript）", "把输出格式切到“普通 PDF”再跑；或检查磁盘空间是否足够。"),
    (re.compile(r"No space left|disk full|磁盘空间", re.I),
     "磁盘空间不足", "清理输出目录所在磁盘后重跑。"),
    (re.compile(r"MemoryError|bad_alloc|Out of memory|Cannot allocate|Killed|内存不足", re.I),
     "内存不足，进程被终止", "关掉其他占内存的程序；或把「单任务线程」调小、减少同时提交的文件数。"),
    (re.compile(r"tessdata|Failed loading language|Could not initialize tesseract|TESSDATA", re.I),
     "Tesseract 语言包缺失或路径不对", "确认 env/share/tessdata 下有 chi_sim.traineddata；或改用 RapidOCR 引擎。"),
    (re.compile(r"rapidocr|onnxruntime|DLL load failed|ImportError|ModuleNotFound", re.I),
     "OCR 引擎初始化失败", "改用另一个引擎重跑；若两个都失败，说明本地运行环境损坏，需重装依赖。"),
    (re.compile(r"Unsupported|not supported|unknown argument|unrecognized arguments|invalid choice", re.I),
     "当前引擎不支持这组参数", "把「重做已有文本层」关掉，或改用 RapidOCR / Tesseract 中另一个引擎。"),
]

_ERR_LINE = re.compile(r"(?i)\b(error|failed|failure|exception|traceback|fatal|cannot|could not|"
                       r"unable|denied|invalid|not found|no such)\b")

_DETAIL_SKIP = re.compile(r"^(Traceback \(most recent call last\)|The above exception|File \"|\^+\s*$|raise )")


def _clean_detail(lines: list[str]) -> str:
    """去掉 traceback 的栈帧噪声，只留真正的报错行。"""
    keep = []
    for ln in lines:
        s = ln.strip()
        if not s or _DETAIL_SKIP.match(s):
            continue
        keep.append(s[:240])
    out = "\n".join(keep[-6:])
    return out[:900]


def explain_failure(code: int | None, log: list[str]) -> tuple[str, str, str]:
    """返回 (一句话原因, 原始报错行, 处理建议)。"""
    clean = [re.sub(r"\x1b\[[0-9;]*m", "", ln).rstrip() for ln in log[-120:]]
    hits = [ln for ln in clean if _ERR_LINE.search(ln)]
    # 优先带上真正报错的那几行，去掉纯进度行
    detail = _clean_detail(hits) or _clean_detail(clean[-8:])
    blob = "\n".join(hits + clean[-8:])
    for rx, title, hint in _ERR_RULES:
        if rx.search(blob):
            return title, detail, hint
    if code is None:
        return "任务异常中断", detail, "打开「运行日志」看完整输出，再点重跑。"
    if code == 2:
        return "OCR 参数不被接受（退出码 2）", detail, "调整输出格式/语言/线程后重跑，或改用另一种引擎。"
    if code == 3:
        return "输入文件读不出来（退出码 3）", detail, "确认文件未损坏、未被占用，重新上传。"
    if code == 4:
        return "输出文件写不进去（退出码 4）", detail, "检查输出目录权限与磁盘空间，或改「覆盖同名输出」重跑。"
    return f"OCR 引擎异常退出（退出码 {code}）", detail, "打开「运行日志」看完整输出；可先换引擎重跑一次。"

_CLOUD_HINTS = {
    "auth": "令牌无效或过期，去「API 设置」重新粘贴并点「测试连接」；或临时改用本地引擎。",
    "rate": "触发官方限流（免费额度或并发已满），等几分钟再重跑，或改用本地引擎。",
    "limit": "官方单文档上限 100 页，先用 PDF 拆分工具切成几份再提交，或改用本地引擎（无页数限制）。",
    "net": "网络或服务端不可达，稍后重试；涉密件建议直接用本地引擎。",
    "timeout": "云端排队/识别超时，可在设置里调大「轮询总超时」，或换本地引擎。",
    "format": "云端返回结构异常，多为服务端临时问题，稍后重跑即可。",
    "api": "官方服务端报错（如队列已满、5xx），不是文件问题，稍后重跑或换本地引擎。",
    "job": "云端识别任务失败，稍后重跑；连续失败请换本地引擎。",
    "font": "缺少可用中文字体，无法在 PDF 上写字，请安装微软雅黑/宋体或文泉驿字体。",
}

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


def _migrate_error(j: dict) -> bool:
    """老任务（改动前失败、只有退出码/英文报错）补上「原因 + 建议」，只跑一次。"""
    if j.get("status") != "error" or j.get("error_hint"):
        return False
    txt = j.get("error") or ""
    seed = [txt] + [str(x) for x in (j.get("error_detail") or "").splitlines()]
    seed += [str(x) for x in (j.get("log") or [])[-40:]]
    seed = [s for s in seed if s.strip()]
    if "官方 API" in txt or "HTTP 4" in txt or "HTTP 5" in txt:
        low = txt
        if "100 页" in low or ("单文档上限" in low):
            hint = _CLOUD_HINTS["limit"]
        elif "队列已满" in low:
            hint = "官方提交队列已满（免费额度或并发占满），等几分钟再重跑；急用可切本地引擎。"
        elif "401" in low or "403" in low or "令牌" in low:
            hint = _CLOUD_HINTS["auth"]
        elif "500" in low or "Internal Server" in low:
            hint = _CLOUD_HINTS["api"]
        else:
            hint = _CLOUD_HINTS["api"]
        title = re.sub(r"（HTTP \d+）$", "", txt).strip()[:90] or "云端识别失败"
        detail = (j.get("error_detail") or txt)[:400]
    else:
        title, detail, hint = explain_failure(j.get("error_code"), seed)
        if not detail:
            detail = txt[:400]
    j["error"], j["error_detail"], j["error_hint"] = title, detail, hint
    save_job(j)
    return True


def load_jobs() -> None:
    migrated = 0
    for f in sorted(JOBS_DIR.glob("*.json")):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if j.get("status") in ("queued", "running"):
            j["status"] = "error"
            j["stage"] = "失败"
            j["error"] = "服务重启，任务被中断"
            j["error_detail"] = f"上次状态：{j.get('stage') or '处理中'}　进度 {round((j.get('progress') or 0) * 100)}%"
            j["error_hint"] = "点「重跑」继续；整份文件会从头再处理一遍。"
            j["finished"] = now()
            save_job(j)
        elif _migrate_error(j):
            migrated += 1
        _jobs[j["id"]] = j
    if migrated:
        print(f"[migrate] {migrated} 个历史失败任务补上了失败原因与建议")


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
        wait_for_memory(j)
        j.update({"status": "running", "stage": "等待引擎启动", "started": now(), "progress": 0.0,
                  "error": None, "error_detail": None, "error_hint": None, "error_code": None})
        save_job(j)

        src = Path(j["src_path"])
        out = Path(j["out_path"])
        txt = Path(j["txt_path"]) if j.get("txt_path") else None

        threads = max(1, min(int(j.get("jobs") or 1), MAX_JOB_THREADS))
        j["log"].append(f"[env] 队列并发上限 {MAX_CONCURRENT} · 本任务线程 {threads} · 可用内存 {avail_mb()} MB")
        args = ["ocrmypdf", "--deskew", "--rotate-pages",
                "--output-type", j["output_type"], "-j", str(threads),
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
                j["error_detail"] = "ocrmypdf 检测到页面已有可提取文本（--skip-text 行为）"
                j["error_hint"] = "勾选「重做已有文本层」再跑；若只想补扫描页，可把 PDF 拆分后单独处理。"
                j["error_code"] = code
                j["finished"] = now()
            else:
                title, detail, hint = explain_failure(code, j["log"])
                if code == 0 and not out.exists():
                    title, hint = "引擎正常退出但没有生成输出文件", "检查输出目录是否可写、磁盘是否已满，然后重跑。"
                j["status"] = "error"
                j["stage"] = "失败"
                j["error"] = title
                j["error_detail"] = detail
                j["error_hint"] = hint
                j["error_code"] = code
                j["finished"] = now()
                j["log"].append(f"[err] {title}")
        except Exception as e:  # noqa: BLE001
            title, detail, hint = explain_failure(None, j["log"])
            j["status"] = "error"
            j["stage"] = "失败"
            j["error"] = f"{type(e).__name__}: {e}"
            j["error_detail"] = detail or f"{type(e).__name__}: {e}"
            j["error_hint"] = hint
            j["finished"] = now()
        finally:
            save_job(j)


def _submit_with_retry(client, src: Path, model: str, payload: dict, j: dict) -> str:
    """官方队列满（HTTP 400）/限流(429)/5xx 时自动退避重试，而不是直接判失败。"""
    tries = 5
    for k in range(tries):
        try:
            return client.submit_file(src, model, payload)
        except CloudError as e:
            msg = str(e)
            low = msg.lower()
            transient = any(s in msg for s in ("队列", "稍后重试")) or any(
                s in low for s in ("queue", "429", "http 5", "timeout", "timed out"))
            if k >= tries - 1 or not transient:
                raise
            wait = API_RETRY_WAIT * (k + 1)
            j["stage"] = f"官方队列繁忙，{wait}s 后重试（{k + 2}/{tries}）"
            j["log"].append(f"[api] 提交被拒（{msg}），{wait}s 后自动重试（第 {k + 2}/{tries} 次）")
            save_job(j)
            time.sleep(wait)
    raise CloudError("提交重试仍失败", "api")


# ---- 超过官方页数上限时：自动分卷 → 逐卷识别 → 合并成一个 PDF ----
def _split_pdf_parts(src: Path, part_dir: Path, chunk: int) -> list[tuple[Path, int, int]]:
    """把 PDF 按 chunk 页切成若干卷，返回 [(分卷路径, 起始页码, 结束页码)]（页码从 1 开始）。"""
    import pikepdf

    part_dir.mkdir(parents=True, exist_ok=True)
    parts: list[tuple[Path, int, int]] = []
    with pikepdf.open(src) as pdf:
        total = len(pdf.pages)
        n = 0
        for lo in range(0, total, chunk):
            hi = min(total, lo + chunk)
            n += 1
            part = pikepdf.new()
            for i in range(lo, hi):
                part.pages.append(pdf.pages[i])
            dst = part_dir / f"part{n}.pdf"
            part.save(dst)
            part.close()
            parts.append((dst, lo + 1, hi))
    return parts


def _merge_pdfs(parts: list[Path], dst: Path) -> None:
    """按顺序把多卷 PDF 合成一个（文本层随页保留）。"""
    import pikepdf

    merged = pikepdf.new()
    for p in parts:
        with pikepdf.open(p) as pdf:
            for pg in pdf.pages:
                merged.pages.append(pg)
    dst.parent.mkdir(parents=True, exist_ok=True)
    merged.save(dst)
    merged.close()


def _api_pdf_one(client: PaddleClient, cfg: dict, model: str, payload: dict,
                 src_pdf: Path, out_pdf: Path, j: dict, page_offset: int,
                 part_no: int, part_total: int, p_lo: float, p_hi: float) -> list[str]:
    """把一份（整份或某一卷）PDF 提交云端、回收结果、写文本层到 out_pdf，返回逐页文本。"""
    tag = f"（第 {part_no}/{part_total} 卷）" if part_total > 1 else ""
    j["stage"] = f"上传到云端{tag}"
    j["progress"] = p_lo
    save_job(j)
    job_id = _submit_with_retry(client, src_pdf, model, payload, j)
    j["cloud_job"] = job_id
    j["log"].append(f"[api] 云端任务已创建：{job_id}{tag}")
    j["stage"] = "云端识别中"
    save_job(j)

    def on_prog(state: str, ep: dict) -> None:
        total = ep.get("totalPages") or 0
        done = ep.get("extractedPages") or 0
        if total:
            j["progress"] = p_lo + (p_hi - p_lo) * 0.8 * min(1.0, done / total)
        if state == "pending":
            j["stage"] = f"云端排队{tag}"
        elif state == "running":
            j["stage"] = f"云端识别 {done}/{total} 页{tag}" if total else f"云端识别中{tag}"
        if done and j.get("cloud_progress") != done:
            j["cloud_progress"] = done
            j["log"].append(f"[api] 已识别 {done}/{total or '?'} 页{tag}")
        save_job(j)

    data = client.wait(job_id, on_prog)
    json_url = (data.get("resultUrl") or {}).get("jsonUrl")
    if not json_url:
        raise CloudError("云端未返回结果地址（resultUrl.jsonUrl）", "format")
    j["stage"] = f"下载识别结果{tag}"
    save_job(j)
    jsonl = client.fetch_jsonl(json_url)
    j["log"].append(f"[api] 本卷结果已下载：{len(jsonl)} 条记录{tag}")

    pages = parse_ocr_pages(jsonl)
    if not pages:
        raise CloudError("云端未返回任何页面结果", "format")
    sizes = page_box_pt(src_pdf)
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
                j["log"].append(f"[api] 第 {page_offset + i + 1} 页图像 {int(img_w)}×{int(img_h)} px")
            else:      # 兜底：官方按 200 DPI 渲染页面
                img_w, img_h = w_pt * 200 / 72, h_pt * 200 / 72
                j["log"].append(f"[api] 第 {page_offset + i + 1} 页尺寸未知，按 200 DPI 估算")
            anchor = (w_pt, h_pt, img_w, img_h)
        overlays[i] = build_page_overlay(w_pt, h_pt, pg["lines"], img_w, img_h)
        j["log"].append(f"[api] 第 {page_offset + i + 1} 页：{len(pg['lines'])} 行文本已生成{tag}")
        j["progress"] = p_lo + (p_hi - p_lo) * (0.8 + 0.2 * (i + 1) / max(1, len(pages)))
        save_job(j)

    j["stage"] = f"写入文本层{tag}"
    save_job(j)
    merge_overlays(src_pdf, out_pdf, overlays)
    return text_of(out_pdf)


def _api_md_one(client: PaddleClient, cfg: dict, model: str, payload: dict,
                src_pdf: Path, j: dict, page_offset: int, part_no: int,
                part_total: int, p_lo: float, p_hi: float) -> list[str]:
    """文档解析模型（Markdown 输出）的同一套提交/轮询/下载逻辑，返回逐页 Markdown。"""
    tag = f"（第 {part_no}/{part_total} 卷）" if part_total > 1 else ""
    j["stage"] = f"上传到云端{tag}"
    j["progress"] = p_lo
    save_job(j)
    job_id = _submit_with_retry(client, src_pdf, model, payload, j)
    j["cloud_job"] = job_id
    j["log"].append(f"[api] 云端任务已创建：{job_id}{tag}")
    j["stage"] = "云端解析中"
    save_job(j)

    def on_prog(state: str, ep: dict) -> None:
        total = ep.get("totalPages") or 0
        done = ep.get("extractedPages") or 0
        if total:
            j["progress"] = p_lo + (p_hi - p_lo) * 0.85 * min(1.0, done / total)
        if state == "pending":
            j["stage"] = f"云端排队{tag}"
        elif state == "running":
            j["stage"] = f"云端解析 {done}/{total} 页{tag}" if total else f"云端解析中{tag}"
        save_job(j)

    data = client.wait(job_id, on_prog)
    json_url = (data.get("resultUrl") or {}).get("jsonUrl")
    if not json_url:
        raise CloudError("云端未返回结果地址（resultUrl.jsonUrl）", "format")
    j["stage"] = f"下载解析结果{tag}"
    save_job(j)
    jsonl = client.fetch_jsonl(json_url)
    md_pages = parse_md_pages(jsonl)
    if not md_pages:
        raise CloudError("云端未返回任何解析内容", "format")
    j["log"].append(f"[api] 本卷解析结果已下载：{len(md_pages)} 页{tag}")
    j["progress"] = p_hi
    save_job(j)
    return md_pages


def run_api_job(j: dict) -> None:
    """PaddleOCR 官方 API（云端）：上传 → 轮询 → 下载结果 → 合成文本层 / 输出 Markdown。"""
    with _sem:
        cfg = get_config()["paddle"]
        t0 = time.time()
        j.update({"status": "running", "stage": "检查文件", "progress": 0.02,
                  "started": now(), "log": [], "error": None, "error_detail": None,
                  "error_hint": None, "error_code": None})
        save_job(j)

        src = Path(j["src_path"])
        out = Path(j["out_path"]) if j.get("out_path") else None
        txt = Path(j["txt_path"]) if j.get("txt_path") else None
        model = j.get("api_model") or cfg.get("model") or "PP-OCRv6"
        j["log"].append(f"[api] 引擎：PaddleOCR 官方 API  ·  模型：{model}")
        j["log"].append(f"[env] 云端并发上限 {API_CONCURRENT}（超过会排队，避免官方判“队列已满”）")
        _api_sem.acquire()
        try:

            if not j.get("redo"):
                try:
                    have = sum(len(p.strip()) for p in text_of(src))
                except Exception:
                    have = 0
                if have > 80:
                    j["status"] = "skipped"
                    j["stage"] = "已有文本层"
                    j["error"] = "该 PDF 已含文本层，未重复识别（可开启“重做文本层”后再试）"
                    j["error_detail"] = "本地抽取到超过 80 个字符，判定已有可检索文本"
                    j["error_hint"] = "勾选「重做已有文本层」再跑；或是这份 PDF 本来就不是扫描件。"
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
            total_pages = j.get("pages") or pages_of(src) or 0
            part_dir = JOBS_DIR.parent / "tmp" / j["id"]
            if total_pages > CLOUD_MAX_PAGES:
                j["stage"] = "拆分分卷"
                save_job(j)
                parts = _split_pdf_parts(src, part_dir, CLOUD_CHUNK_PAGES)
                j["split_parts"] = len(parts)
                j["log"].append(f"[split] 全文 {total_pages} 页，超过官方 {CLOUD_MAX_PAGES} 页上限，"
                                f"自动拆成 {len(parts)} 卷（每卷 ≤{CLOUD_CHUNK_PAGES} 页），识别完再合并")
            else:
                parts = [(src, 1, total_pages or 1)]

            n_parts = len(parts)
            done_pages = 0
            if is_ocr_model(model):
                outs: list[Path] = []
                all_text: list[str] = []
                for k, (psrc, a, b) in enumerate(parts, 1):
                    span = max(1, b - a + 1)
                    p_lo = 0.05 + 0.68 * done_pages / max(1, total_pages)
                    p_hi = 0.05 + 0.68 * (done_pages + span) / max(1, total_pages)
                    if out is None:
                        raise CloudError("输出路径缺失", "format")
                    if n_parts == 1:
                        tmp_out = out
                    else:
                        tmp_out = part_dir / f"part{k}_ocr.pdf"
                        j["log"].append(f"[split] 第 {k}/{n_parts} 卷：第 {a}-{b} 页（共 {span} 页）")
                    all_text += _api_pdf_one(client, cfg, model, payload, psrc, tmp_out,
                                             j, a - 1, k, n_parts, p_lo, p_hi)
                    outs.append(tmp_out)
                    done_pages += span

                if n_parts > 1:
                    j["stage"] = "合并分卷"
                    j["progress"] = 0.76
                    save_job(j)
                    _merge_pdfs(outs, out)
                    j["log"].append(f"[split] 已把 {n_parts} 卷合并为一个 PDF：{out.name}")
                    pages_text = text_of(out)
                else:
                    pages_text = all_text

                j["text_pages"] = pages_text
                j["out_kind"] = "pdf"
                j["pages_out"] = pages_of(out)
                j["size_out"] = out.stat().st_size
                j["chars"] = sum(len(p.replace(" ", "").replace("\n", "")) for p in pages_text)
                if txt:
                    txt.write_text("\n".join(f"—— 第 {i + 1} 页 ——\n{t}" for i, t in enumerate(pages_text)),
                                   encoding="utf-8")
            else:
                md_all: list[str] = []
                for k, (psrc, a, b) in enumerate(parts, 1):
                    span = max(1, b - a + 1)
                    p_lo = 0.05 + 0.68 * done_pages / max(1, total_pages)
                    p_hi = 0.05 + 0.68 * (done_pages + span) / max(1, total_pages)
                    if n_parts > 1:
                        j["log"].append(f"[split] 第 {k}/{n_parts} 卷：第 {a}-{b} 页")
                    md_all += _api_md_one(client, cfg, model, payload, psrc, j, a - 1,
                                          k, n_parts, p_lo, p_hi)
                    done_pages += span
                if not md_all:
                    raise CloudError("云端未返回任何解析内容", "format")
                if out is not None and out.suffix.lower() == ".md":
                    md_path = out
                else:
                    md_path = (out.with_suffix(".md") if out else OUT_DIR / "api_result.md")
                md_path.parent.mkdir(parents=True, exist_ok=True)
                md_path.write_text("\n\n".join(f"<!-- 第 {i + 1} 页 -->\n{t}" for i, t in enumerate(md_all)),
                                   encoding="utf-8")
                if txt:
                    txt.write_text("\n\n".join(md_all), encoding="utf-8")
                j["md_path"] = str(md_path)
                j["out_path"] = str(md_path)
                j["out_kind"] = "md"
                j["text_pages"] = md_all
                j["pages_out"] = len(md_all)
                j["size_out"] = md_path.stat().st_size
                j["chars"] = len("".join(md_all).replace(" ", "").replace("\n", ""))
                j["stage"] = "已生成 Markdown"

            if n_parts > 1:     # 分卷临时文件用完即删
                import shutil as _sh
                _sh.rmtree(part_dir, ignore_errors=True)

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
            j["error_code"] = e.kind
            j["error_detail"] = "\n".join(j["log"][-4:])
            j["error_hint"] = _CLOUD_HINTS.get(e.kind, "稍后重跑；仍失败请改用本地引擎。")
            j["duration"] = round(time.time() - t0, 1)
            j["finished"] = now()
            j["log"].append(f"[api] 失败（{e.kind}）：{e}")
        except Exception as e:  # noqa: BLE001
            j["status"] = "error"
            j["stage"] = "失败"
            j["error"] = f"{type(e).__name__}: {e}"
            j["error_detail"] = "\n".join(j["log"][-4:])
            j["error_hint"] = "这是程序侧异常（多为文件或字体问题），可先改用本地引擎重跑；仍失败请看运行日志。"
            j["duration"] = round(time.time() - t0, 1)
            j["finished"] = now()
            j["log"].append(f"[api] 异常：{type(e).__name__}: {e}")
        finally:
            _api_sem.release()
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

    # 版本号在一台机器上不会变，缓存 10 分钟：避免界面每次轮询都去起 4 个子进程（满载时会拖慢整个面板）
    global _ver_cache, _ver_ts
    if not _ver_cache or time.time() - _ver_ts > 600:
        _ver_cache = {
            "ocrmypdf": ver(["ocrmypdf", "--version"]),
            "tesseract": ver(["tesseract", "--version"]),
            "ghostscript": ver(["gs", "--version"]),
            "qpdf": ver(["qpdf", "--version"]),
        }
        _ver_ts = time.time()

    done = [j for j in _jobs.values() if j["status"] == "done"]
    st = {k: sum(1 for j in _jobs.values() if j.get("status") == k)
          for k in ("queued", "running", "done", "error", "skipped")}
    return {
        "server": "ok",
        "versions": _ver_cache,
        "queue": {"running": st["running"], "queued": st["queued"],
                  "limit": MAX_CONCURRENT, "threads": MAX_JOB_THREADS, "api": API_CONCURRENT},
        "mem": {"free_mb": avail_mb(), "per_job_mb": MEM_PER_JOB_MB, "min_free_mb": MIN_FREE_MB},
        "stats": {
            "total": len(_jobs),
            "done": len(done),
            "error": st["error"],
            "skipped": st["skipped"],
            "running": st["running"],
            "queued": st["queued"],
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


_VALID_ENGINES = ("rapidocr", "tesseract", "api")


def requeue(j: dict, engine: str | None = None, redo: bool | None = None) -> dict:
    """把任务放回队列；engine 可换成另一个引擎（云端文档解析输出 .md，切回本地时改回 .pdf）。"""
    if j.get("status") in ("running", "queued"):
        raise HTTPException(409, "任务已在队列中，无需重跑")
    if redo is not None:
        j["redo"] = bool(redo)
    if engine in _VALID_ENGINES and engine != j.get("engine"):
        if engine == "api" and not get_config()["paddle"].get("token"):
            raise HTTPException(400, "尚未配置 PaddleOCR 令牌，无法切到云端引擎")
        j["engine"] = engine
        if engine == "api":
            j["api_model"] = j.get("api_model") or get_config()["paddle"].get("model") or "PP-OCRv6"
        else:
            j["api_model"] = ""
            out = Path(j["out_path"])
            if out.suffix.lower() == ".md":
                j["out_path"] = str(out.with_suffix(".pdf"))
            txt = Path(j["txt_path"]) if j.get("txt_path") else None
            if txt and txt.suffix.lower() == ".md":
                j["txt_path"] = str(txt.with_suffix(".txt"))
            j["out_kind"] = "pdf"
    if not Path(j["src_path"]).exists():
        raise HTTPException(409, "原始文件已不存在，请重新上传")
    j.update({"status": "queued", "stage": "排队中", "step": None, "progress": 0.0,
              "error": None, "error_detail": None, "error_hint": None, "error_code": None,
              "log": [], "duration": None, "finished": None, "started": None,
              "cloud_progress": None, "cloud_job": None, "chars": 0})
    j["log"].append(f"[retry] 重新排队 · 引擎 {j['engine']}")
    save_job(j)
    target = run_api_job if j.get("engine") == "api" else run_job
    threading.Thread(target=target, args=(j,), daemon=True).start()
    return j


@app.post("/api/jobs/{jid}/retry")
def retry_job(jid: str, engine: str = "", payload: dict | None = None) -> dict:
    j = _jobs.get(jid)
    if not j:
        raise HTTPException(404, "任务不存在")
    payload = payload or {}
    eng = (engine or payload.get("engine") or "").strip() or None
    redo = payload.get("redo")
    return strip(requeue(j, eng, bool(redo) if redo is not None else None))


@app.post("/api/jobs/retry-failed")
def retry_failed(payload: dict | None = None) -> dict:
    """一键重跑所有失败任务；可传 engine 把失败的云端任务改成本地引擎重跑。"""
    payload = payload or {}
    eng = (payload.get("engine") or "").strip() or None
    ids = payload.get("ids") or [k for k, v in _jobs.items() if v.get("status") == "error"]
    queued: list[str] = []
    skipped: list[dict] = []
    for jid in ids[:300]:
        j = _jobs.get(jid)
        if not j or j.get("status") != "error":
            continue
        try:
            requeue(j, eng)
            queued.append(jid)
        except HTTPException as e:
            skipped.append({"id": jid, "reason": e.detail})
    return {"ok": True, "queued": len(queued), "ids": queued, "skipped": skipped}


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
