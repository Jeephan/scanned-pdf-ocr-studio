"""生成一张“仿真扫描件”示例 PDF（内容全为虚构，用于演示 / 测试 / 截图）。

用法：python scripts/make_demo_scan.py  [输出路径]  [页数]
默认输出 examples/demo-contract.pdf，2 页 A4，200 DPI，带轻微倾斜与噪点。
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

DPI = 200
W, H = int(8.27 * DPI), int(11.69 * DPI)  # A4
MARGIN = int(0.85 * DPI)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
]


def load_font(size: int) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


PAGE1 = [
    ("title", "设 备 采 购 合 同"),
    ("sub", "（示例文档 · 内容均为虚构，仅用于演示）"),
    ("gap", ""),
    ("line", "合同编号：DEMO-2026-0042"),
    ("line", "甲方：星野科技有限公司"),
    ("line", "乙方：云岚信息技术有限公司"),
    ("gap", ""),
    ("body", "根据《中华人民共和国民法典》及相关法律法规，甲乙双方本着平等自愿、诚实信用的原则，"),
    ("body", "就甲方向乙方采购网络设备及相关服务事宜，经友好协商，达成如下条款："),
    ("gap", ""),
    ("h", "第一条  标的与金额"),
    ("body", "1.1 乙方向甲方提供交换机 12 台（型号 S5735-L48T4X-A1）、路由器 4 台（型号 AR6121E-S）。"),
    ("body", "1.2 合同总金额为人民币 1,234,500.00 元（大写：壹佰贰拾叁万肆仟伍佰元整），含税。"),
    ("body", "1.3 上述价格包含设备运输、安装调试及三年原厂质保服务费用。"),
    ("gap", ""),
    ("h", "第二条  交付与验收"),
    ("body", "2.1 乙方应于合同生效之日起 30 个日历日内完成到货，交付地点为甲方指定机房。"),
    ("body", "2.2 甲方应在收到货物后 7 个工作日内组织验收，验收标准见附件一《技术规格书》。"),
    ("body", "2.3 验收不合格的，乙方应在 15 日内更换或整改，并承担由此产生的全部费用。"),
    ("gap", ""),
    ("h", "第三条  付款方式"),
    ("body", "3.1 合同签订后 5 个工作日内，甲方支付合同总额的 30% 作为预付款。"),
    ("body", "3.2 设备到货并验收合格后 15 个工作日内，甲方支付合同总额的 60%。"),
    ("body", "3.3 剩余 10% 作为质保金，于质保期满且无质量问题后 30 日内一次付清。"),
    ("gap", ""),
    ("line", "甲方（盖章）：____________________        乙方（盖章）：____________________"),
    ("line", "授权代表：_______________                授权代表：_______________"),
    ("line", "签订日期：2026 年 03 月 18 日            签订日期：2026 年 03 月 18 日"),
]

PAGE2 = [
    ("h", "第四条  违约责任"),
    ("body", "4.1 任何一方未按约定履行义务，应向守约方支付合同总额 5% 的违约金。"),
    ("body", "4.2 因不可抗力导致合同无法履行的，双方互不承担违约责任，但应及时书面通知对方。"),
    ("gap", ""),
    ("h", "第五条  保密条款"),
    ("body", "5.1 双方对在履行本合同过程中知悉的对方商业秘密负有保密义务，保密期限为三年。"),
    ("body", "5.2 未经对方书面同意，任何一方不得向第三方披露本合同内容及相关技术资料。"),
    ("gap", ""),
    ("h", "第六条  争议解决"),
    ("body", "6.1 因本合同引起的争议，双方应友好协商解决；协商不成的，提交甲方所在地人民法院诉讼解决。"),
    ("body", "6.2 本合同的订立、效力、解释、履行及争议解决均适用中华人民共和国法律。"),
    ("gap", ""),
    ("h", "第七条  其他"),
    ("body", "7.1 本合同一式肆份，甲乙双方各执贰份，具有同等法律效力。"),
    ("body", "7.2 本合同自双方签字盖章之日起生效。附件与本合同具有同等效力。"),
    ("gap", ""),
    ("line", "附件：一、《技术规格书》  二、《售后服务承诺书》"),
    ("gap", ""),
    ("line", "联系人：陈工    电话：020-8888 0000    邮箱：demo@example.com"),
]


def render(lines: list[tuple[str, str]]) -> Image.Image:
    img = Image.new("L", (W, H), 252)
    d = ImageDraw.Draw(img)
    y = MARGIN
    for kind, text in lines:
        if kind == "gap":
            y += int(0.34 * DPI)
            continue
        if kind == "title":
            f = load_font(int(0.30 * DPI))
            w = d.textlength(text, font=f)
            d.text(((W - w) / 2, y), text, font=f, fill=18)
            y += int(0.52 * DPI)
        elif kind == "sub":
            f = load_font(int(0.13 * DPI))
            w = d.textlength(text, font=f)
            d.text(((W - w) / 2, y), text, font=f, fill=110)
            y += int(0.42 * DPI)
        elif kind == "h":
            f = load_font(int(0.165 * DPI))
            d.text((MARGIN, y), text, font=f, fill=20)
            y += int(0.32 * DPI)
        elif kind == "body":
            f = load_font(int(0.145 * DPI))
            d.text((MARGIN + int(0.06 * DPI), y), text, font=f, fill=32)
            y += int(0.29 * DPI)
        else:
            f = load_font(int(0.145 * DPI))
            d.text((MARGIN, y), text, font=f, fill=32)
            y += int(0.30 * DPI)
    return img


def make_scan(img: Image.Image, angle: float = 0.7) -> Image.Image:
    """模拟扫描：轻微旋转 + 灰度噪点 + 轻微模糊 + 边缘阴影。"""
    img = img.rotate(angle, resample=Image.BICUBIC, fillcolor=252, expand=False)
    img = img.filter(ImageFilter.GaussianBlur(0.4))
    px = img.load()
    rnd = random.Random(7)
    for _ in range(int(W * H * 0.004)):
        x, y = rnd.randrange(W), rnd.randrange(H)
        v = rnd.randint(150, 240)
        px[x, y] = v
    # 左侧装订阴影
    grad = Image.new("L", (W, 1))
    for x in range(W):
        grad.putpixel((x, 0), max(0, int(26 * (1 - x / (W * 0.06))) if x < W * 0.06 else 0))
    shade = Image.new("L", (W, H), 0)
    shade.paste(Image.new("L", (W, H)), (0, 0))
    band = grad.resize((W, H))
    img = Image.composite(Image.new("L", (W, H), 120), img, band.point(lambda v: v * 2))
    del shade
    return img


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("examples/demo-contract.pdf")
    pages = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    out.parent.mkdir(parents=True, exist_ok=True)
    content = [PAGE1, PAGE2]
    imgs = []
    for i in range(pages):
        imgs.append(make_scan(render(content[i % 2])).convert("RGB"))
    imgs[0].save(out, "PDF", resolution=DPI, save_all=True, append_images=imgs[1:])
    print(f"生成 {out} · {pages} 页 · {out.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
