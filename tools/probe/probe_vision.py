"""测 DeepSeek 端点是否支持视觉输入（image_url）。"""
from __future__ import annotations

import base64
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from superstar.config import load  # noqa: E402

cfg = load()
ai = cfg.ai

# 画一张写着 "3+5=?" 的图，让模型算
img = Image.new("RGB", (240, 90), "white")
d = ImageDraw.Draw(img)
d.text((18, 30), "3 + 5 = ?", fill="black")
buf = io.BytesIO()
img.save(buf, format="PNG")
b64 = base64.b64encode(buf.getvalue()).decode()
print("测试图大小:", len(b64), "bytes(base64)")

models = ["deepseek-flash", "deepseek-v4-pro"]
for model in models:
    body = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "图里写的是什么算式？结果是多少？只回一句话。"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            }
        ],
        "max_tokens": 60,
        "temperature": 0,
    }
    try:
        r = requests.post(
            ai.endpoint,
            headers={"Authorization": f"Bearer {ai.api_key}", "Content-Type": "application/json"},
            json=body,
            timeout=60,
        )
        print(f"\n[{model}] {r.status_code}")
        print("  ", (r.text or "")[:300])
    except Exception as exc:  # noqa: BLE001
        print(f"\n[{model}] ERROR {exc}")
