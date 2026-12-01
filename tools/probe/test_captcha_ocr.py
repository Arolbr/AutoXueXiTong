"""验证码预处理 + OCR：放大、灰度、二值化、去除干扰线。"""
from __future__ import annotations

import base64
import sys
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ocr import get_ocr  # noqa: E402

p = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "data" / "captcha_1.png"
raw = p.read_bytes()
ocr = get_ocr()

try:
    from PIL import Image, ImageOps, ImageFilter
except ImportError:
    print("缺 Pillow")
    sys.exit(1)

im = Image.open(BytesIO(raw)).convert("RGB")
print(f"原图 {im.size}")


def try_ocr(img: Image.Image, label: str) -> str:
    buf = BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    txt = ocr.recognize(b64)
    print(f"  {label:22s} -> {txt!r}")
    return str(txt or "")


variants = []
# 1) 原图
variants.append((im, "原图"))
# 2) 放大 4 倍
big = im.resize((im.width * 4, im.height * 4), Image.LANCZOS)
variants.append((big, "放大4x"))
# 3) 灰度 + 二值化（深色字 -> 黑）
g = ImageOps.grayscale(im)
bw = g.point(lambda x: 0 if x < 140 else 255)
variants.append((bw.resize((bw.width * 4, bw.height * 4), Image.LANCZOS), "灰度二值140x4"))
# 4) 二值化 + 中值滤波（去细线）
bw2 = g.point(lambda x: 0 if x < 170 else 255).filter(ImageFilter.MedianFilter(3))
variants.append((bw2.resize((bw2.width * 4, bw2.height * 4), Image.LANCZOS), "二值170+中值x4"))
# 5) 反相（白字黑底，有些 OCR 更吃这套）
inv = ImageOps.invert(bw)
variants.append((inv.resize((inv.width * 4, inv.height * 4), Image.LANCZOS), "反相x4"))
# 6) 只取蓝色通道（字是蓝的，背景白）
r, gg, b = im.split()
variants.append((b.resize((b.width * 4, b.height * 4), Image.LANCZOS), "蓝通道x4"))

print("\n各变体识别结果:")
best = ""
for img, label in variants:
    t = try_ocr(img, label)
    cleaned = "".join(ch for ch in t if ch.isalnum())
    if len(cleaned) >= 4 and not best:
        best = cleaned[:4]
print(f"\n最可信: {best!r}  （人工看图应为 CXpt）")
