"""下载视频模块 JS，抠出进度上报的参数构造。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "dump"
OUT.mkdir(parents=True, exist_ok=True)

urls = [
    "https://mooc1.chaoxing.com/ananas/modules/video/index.js?v=2026-1027-001",
    "https://mooc1.chaoxing.com/ananas/videojs-ext/videojs-ext.min.js?v=2026-1113-2201",
]
hdr = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://mooc1.chaoxing.com/ananas/modules/video/index.html",
}
for u in urls:
    try:
        r = requests.get(u, headers=hdr, timeout=30)
        name = u.rsplit("/", 1)[-1].split("?")[0]
        (OUT / name).write_text(r.text or "", encoding="utf-8", errors="ignore")
        print(f"{name}: {r.status_code} {len(r.text or '')}")
    except Exception as exc:  # noqa: BLE001
        print("ERR", u, exc)

js = (OUT / "index.js").read_text(encoding="utf-8", errors="ignore")
print("\n=== multimedia/log 相关 ===")
for m in re.finditer(r"multimedia/log", js):
    i = m.start()
    seg = re.sub(r"\s+", " ", js[max(0, i - 1500): i + 1500])
    print(seg[:2600])
    print("-" * 90)
    break

print("\n=== otherInfo 出现次数 ===", js.count("otherInfo"))
i = js.find("otherInfo")
if i > 0:
    print(re.sub(r"\s+", " ", js[max(0, i - 1200): i + 1200])[:2400])
