"""Verify the invisible text layer of a cloud-OCR result.

Checks (1) whether page pixels were altered, (2) whether character boxes land on the
printed glyphs, and writes an annotated preview PNG.

Usage:
    python scripts/check_cloud_layer.py SRC.pdf OUT.pdf [--png preview.png] [--dpi 200]
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pypdfium2 as pdfium
from PIL import ImageDraw


def main() -> None:
    ap = argparse.ArgumentParser(description="校验云端引擎产出的文本层")
    ap.add_argument("src", type=Path, help="原始扫描件 PDF")
    ap.add_argument("out", type=Path, help="OCR 后的 PDF（带不可见文本层）")
    ap.add_argument("--png", type=Path, default=Path("cloud_layer_check.png"))
    ap.add_argument("--dpi", type=float, default=200.0)
    args = ap.parse_args()

    scale = args.dpi / 72.0
    src_img = pdfium.PdfDocument(str(args.src))[0].render(scale=scale).to_pil().convert("RGB")
    out_doc = pdfium.PdfDocument(str(args.out))
    out_img = out_doc[0].render(scale=scale).to_pil().convert("RGB")

    # (1) pixel diff, sampled every 4px
    diff = 0
    big = 0
    sp, op = src_img.load(), out_img.load()
    for y in range(0, src_img.height, 4):
        for x in range(0, src_img.width, 4):
            a, b = sp[x, y], op[x, y]
            d = abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2])
            diff += d
            if d > 48:
                big += 1
    print(f"pixel diff (4px sampling) = {diff}   strongly changed px = {big}")

    # (2) character boxes
    annotated = out_img.copy()
    draw = ImageDraw.Draw(annotated)
    tp = out_doc[0].get_textpage()
    n = tp.count_chars()
    h_pt = out_doc[0].get_height()
    boxes = 0
    for i in range(n):
        try:
            l, b, r, t = tp.get_charbox(i)
        except Exception:
            continue
        if r - l <= 0 or t - b <= 0:
            continue
        boxes += 1
        draw.rectangle([l * scale, (h_pt - t) * scale, r * scale, (h_pt - b) * scale],
                       outline=(255, 0, 0), width=1)
    print(f"character boxes = {boxes}   page = {out_img.width}x{out_img.height}")

    args.png.parent.mkdir(parents=True, exist_ok=True)
    annotated.save(args.png)
    print("annotated preview saved:", args.png, args.png.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
