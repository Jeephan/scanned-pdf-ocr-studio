"""把超过官方 100 页上限的 PDF 拆成若干份“可直接提交”的分卷。

用法：
    python scripts/split_for_cloud.py 输入.pdf [--pages 90] [--out 目录]

为什么需要：PaddleOCR 官方 API 单文档上限 100 页（超过直接 HTTP 400），
本地引擎没有页数限制。云端任务只想用官方模型时，先用本脚本切分，
再把生成的 part 文件逐个拖进工作台——每份都是完整可搜索 PDF，页码连续。
"""
from __future__ import annotations

import argparse
from pathlib import Path


def split_pdf(src: Path, pages_per_part: int, out_dir: Path | None = None) -> list[Path]:
    import pikepdf

    out_dir = out_dir or src.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    made: list[Path] = []
    with pikepdf.open(src) as pdf:
        total = len(pdf.pages)
        if total <= pages_per_part:
            print(f"{src.name}: 共 {total} 页，未超过 {pages_per_part} 页上限，无需拆分")
            return []
        n = (total + pages_per_part - 1) // pages_per_part
        for k in range(n):
            lo = k * pages_per_part
            hi = min(total, lo + pages_per_part)
            part = pikepdf.new()
            for i in range(lo, hi):
                part.pages.append(pdf.pages[i])
            dst = out_dir / f"{src.stem}_part{k + 1}of{n}.pdf"
            part.save(dst)
            part.close()
            made.append(dst)
            print(f"  ✅ 第 {k + 1}/{n} 份：第 {lo + 1}-{hi} 页 → {dst.name}（{dst.stat().st_size / 1048576:.1f} MB）")
    return made


def main() -> None:
    ap = argparse.ArgumentParser(description="按页数拆分 PDF（用于绕过云端 100 页限制）")
    ap.add_argument("pdf", nargs="+", help="输入 PDF 路径，可多个")
    ap.add_argument("--pages", type=int, default=90, help="每份最多多少页（默认 90，给 100 页上限留余量）")
    ap.add_argument("--out", default=None, help="输出目录（默认与输入同目录）")
    args = ap.parse_args()
    out = Path(args.out) if args.out else None
    for p in args.pdf:
        src = Path(p)
        if not src.exists():
            print(f"跳过（不存在）：{src}")
            continue
        split_pdf(src, args.pages, out)


if __name__ == "__main__":
    main()
