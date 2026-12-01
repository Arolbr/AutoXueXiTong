"""本地 OCR 实测：识别题目截图，和真实文字比对。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from rapidocr_onnxruntime import RapidOCR  # noqa: E402

# 截图里实际显示的文字（我人工核对过）
TRUTH = (
    "人体细胞有23对同源染色体，在下列细胞中各有多少条染色体？"
    "1. 初级精母细胞 2. 次级精母细胞 3. 精子 4. 原精细胞 5. 极体"
)

ocr = RapidOCR()
for name in ("q1.png", "q2.png"):
    p = ROOT / "data" / "dump" / name
    if not p.exists():
        print(f"{name} 不存在，跳过")
        continue
    t0 = time.time()
    result, elapse = ocr(str(p))
    cost = time.time() - t0
    texts = [r[1] for r in (result or [])]
    joined = "".join(texts).replace(" ", "")
    print(f"\n=== {name} ===   {cost:.2f}s   识别 {len(texts)} 段")
    for t in texts[:12]:
        print("   ", t)
    if name == "q1.png":
        truth = TRUTH.replace(" ", "")
        hit = sum(1 for ch in truth if ch in joined)
        print(f"\n字符覆盖率: {hit}/{len(truth)} = {hit / len(truth) * 100:.1f}%")
        print("真值:", TRUTH[:70])
        print("识别:", joined[:70])
