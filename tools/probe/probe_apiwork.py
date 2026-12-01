"""请求 mooc-ans/api/work，看题目 JSON 结构。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

WID = "d27a1a6ebe8c4c59a4db7b380e7c65f9"
KID = "881714752"
REF = f"https://mooc1.chaoxing.com/ananas/modules/work/index.html?v=2025-1028-1629&castscreen=0"

url = "https://mooc1.chaoxing.com/mooc-ans/api/work"
params = {
    "api": "1", "workId": WID, "jobid": f"work-{WID}", "originJobId": f"work-{WID}",
    "needRedirect": "true", "skipHeader": "true", "knowledgeid": KID,
}
r = s.get(url, params=params, referer=REF)
body = r.text or ""
print("status", r.status_code, "len", len(body))
(ROOT / "data" / "dump" / "api_work.json").write_text(body, encoding="utf-8", errors="ignore")
print("head:", body[:300])

try:
    js = json.loads(body)
    print("\ntop keys:", list(js)[:20])
    def walk(o, d=0):
        if d > 2:
            return
        if isinstance(o, dict):
            for k, v in list(o.items())[:12]:
                t = type(v).__name__
                n = len(v) if isinstance(v, (list, dict, str)) else ""
                print("  " * (d + 1) + f"{k}: {t} {n}")
                if isinstance(v, (dict, list)):
                    walk(v, d + 1)
        elif isinstance(o, list) and o:
            walk(o[0], d + 1)
    walk(js)
except ValueError:
    print("非 JSON")
