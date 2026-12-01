"""用 ddddocr 识别学习通 9010 验证码。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import ddddocr  # noqa: E402

ocr = ddddocr.DdddOcr(show_ad=False)

paths = sorted((ROOT / "data").glob("captcha_*.png"))
if not paths:
    print("没有验证码图片")
    sys.exit(1)

for p in paths:
    raw = p.read_bytes()
    print(f"\n{p.name}  ({len(raw)} bytes)")
    # 原图
    print("  原图       ->", repr(ocr.classification(raw)))
    # 带透明通道版（有些验证码背景透明）
    try:
        print("  beta(旧模型) ->", repr(ocr.classification(raw, probability=False)))
    except Exception as exc:  # noqa: BLE001
        print("  beta 失败:", exc)
    # 放大版
    try:
        from io import BytesIO

        from PIL import Image

        im = Image.open(BytesIO(raw)).convert("RGB")
        for scale in (2, 3, 4):
            big = im.resize((im.width * scale, im.height * scale), Image.LANCZOS)
            buf = BytesIO()
            big.save(buf, format="PNG")
            r = ocr.classification(buf.getvalue())
            print(f"  放大{scale}x      -> {r!r}")
    except Exception as exc:  # noqa: BLE001
        print("  放大失败:", exc)
