"""打印 dump 文件里指定关键词的每一处上下文。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "dump"
name = sys.argv[1] if len(sys.argv) > 1 else "ch_sc_mooc2.html"
kw = sys.argv[2] if len(sys.argv) > 2 else "catalog"
limit = int(sys.argv[3]) if len(sys.argv) > 3 else 12

h = (D / name).read_text(encoding="utf-8", errors="ignore")
start = 0
n = 0
while n < limit:
    i = h.find(kw, start)
    if i < 0:
        break
    seg = h[max(0, i - 260): i + 260].replace("\n", " ").replace("\t", " ")
    print(f"[{i}] ...{seg}...")
    print("-" * 100)
    start = i + len(kw)
    n += 1
print(f"total occurrences: {h.count(kw)}")
