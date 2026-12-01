"""列出一个 HTML 里所有 id / iframe / 关键标签，判断页面骨架。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
name = sys.argv[1] if len(sys.argv) > 1 else "ch_sc_mooc2.html"
h = (ROOT / "data" / "dump" / name).read_text(encoding="utf-8", errors="ignore")

print("=== id 列表 ===")
ids = re.findall(r'\bid="([^"]{1,40})"', h)
print(" ".join(dict.fromkeys(ids))[:2000])

print("\n=== iframe ===")
for m in re.finditer(r"<iframe[^>]*>", h):
    print(" ", m.group(0)[:300])

print("\n=== body 起始后 1200 字符 ===")
b = h.find("<body")
print(h[b: b + 1200].replace("\n", " ")[:1200])

print("\n=== 含 cur 的 id ===")
print([x for x in dict.fromkeys(ids) if x.startswith("cur")][:20])
