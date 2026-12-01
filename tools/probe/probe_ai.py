"""测 AI key 与模型名是否可用。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from superstar.config import load  # noqa: E402

cfg = load()
ai = cfg.ai
print("base_url:", ai.base_url)
print("model   :", ai.model)
print("key     :", (ai.api_key[:7] + "..." + ai.api_key[-4:]) if ai.api_key else "(空)")

if not ai.api_key:
    print("没有 key，退出")
    sys.exit(0)

# 1) 先列出可用模型（部分服务商支持 /models）
try:
    r = requests.get(
        ai.base_url.rstrip("/") + "/models",
        headers={"Authorization": f"Bearer {ai.api_key}"},
        timeout=20,
    )
    print("\n[GET /models]", r.status_code)
    if r.status_code == 200:
        try:
            data = r.json().get("data", [])
            print("  可用模型:", [m.get("id") for m in data][:12])
        except ValueError:
            print("  ", r.text[:200])
    else:
        print("  ", r.text[:300])
except Exception as exc:  # noqa: BLE001
    print("[GET /models] ERROR", exc)

# 2) 实际调一次补全
body = {
    "model": ai.model,
    "messages": [{"role": "user", "content": "只回一个字：好"}],
    "max_tokens": 16,
    "temperature": 0,
}
try:
    r = requests.post(
        ai.endpoint,
        headers={"Authorization": f"Bearer {ai.api_key}", "Content-Type": "application/json"},
        json=body,
        timeout=40,
    )
    print("\n[POST chat/completions]", r.status_code)
    print("  ", r.text[:400])
except Exception as exc:  # noqa: BLE001
    print("[POST] ERROR", exc)
