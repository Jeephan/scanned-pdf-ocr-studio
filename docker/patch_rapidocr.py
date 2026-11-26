"""关闭 ocrmypdf 内置 RapidOCR 插件的 return_word_box。

原因：插件默认 `'Global.return_word_box': True`，会逐字返回词框，导致 OCR 文本层里的
字母数字串被插空格（`FSJC-2026-0087` 变成 `F S J C - 2 0 2 6 ...`），检索直接失效。

Docker 构建期执行：python docker/patch_rapidocr.py
若找不到插件文件（未安装 rapidocr extra），只打印警告，不中断构建。
"""
from __future__ import annotations

import sys
from pathlib import Path


def find_plugin() -> Path | None:
    try:
        import ocrmypdf  # noqa: F401
    except ImportError:
        return None
    root = Path(ocrmypdf.__file__).resolve().parent
    cand = root / "builtin_plugins" / "rapidocr_ocr.py"
    return cand if cand.exists() else None


def main() -> int:
    f = find_plugin()
    if not f:
        print("[patch] ocrmypdf rapidocr plugin not found — skip (Tesseract engine still works)")
        return 0

    txt = f.read_text(encoding="utf-8")
    if "'Global.return_word_box': True" not in txt and "return_word_box=rec" not in txt:
        print(f"[patch] already patched: {f}")
        return 0

    Backup = f.with_suffix(".py.orig")
    if not Backup.exists():
        Backup.write_text(txt, encoding="utf-8")

    txt = txt.replace("'Global.return_word_box': True,", "'Global.return_word_box': False,")
    txt = txt.replace("        return_word_box=rec,", "        return_word_box=False,")
    f.write_text(txt, encoding="utf-8")
    print(f"[patch] applied: {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
