"""解析 knowledge/cards 返回 HTML 里的 iframe data JSON，得到任务点清单。"""
from __future__ import annotations

import html as html_mod
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
body = (ROOT / "data" / "dump" / "cards_resp.html").read_text(encoding="utf-8", errors="ignore")

print(f"body {len(body)}B, iframe {body.count('<iframe')} 个\n")
for i, m in enumerate(re.finditer(r"<iframe[^>]*>", body), 1):
    tag = m.group(0)
    module = re.search(r'module="([^"]*)"', tag)
    data = re.search(r'data="([^"]*)"', tag)
    print(f"--- iframe {i}: module={module.group(1) if module else '?'} ---")
    if data:
        raw = html_mod.unescape(data.group(1))
        try:
            js = json.loads(raw)
            for k, v in js.items():
                sval = str(v)
                print(f"    {k:16s} = {sval[:70]}")
        except json.JSONDecodeError:
            print("    raw:", raw[:300])

print("\n=== 其它 module 属性 ===")
for m in re.finditer(r'module="([^"]*)"', body):
    print(" ", m.group(1))

print("\n=== 是否含 _jobid / jobid ===")
for kw in ("_jobid", "jobid", "dtoken", "isPassed", "answerid"):
    print(f"  {kw}: {body.count(kw)}")
i = body.find("_jobid")
if i > 0:
    print(" ", body[max(0, i - 200): i + 300])
