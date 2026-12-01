"""对比多个 dump 文件里的章节线索。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "dump"

KEYS = ("chapter_item", "chapterId", "knowledge", "studentstudy", "catalog", "data-url", "jobcount")

for f in sorted(D.glob("ch_*.html")):
    h = f.read_text(encoding="utf-8", errors="ignore")
    print(f"\n===== {f.name} ({len(h)}B) =====")
    for k in KEYS:
        print(f"  {k:14s} {h.count(k)}")
    links = re.findall(r'href="([^"]{5,180})"', h)
    rel = [x for x in links if any(t in x for t in ("studentstudy", "knowledge", "chapter", "mycourse"))]
    print("  -- 相关链接 --")
    for x in list(dict.fromkeys(rel))[:8]:
        print("    ", x[:180])
    for kw in ("chapter_item", "chapterId", "studentstudy"):
        i = h.find(kw)
        if i > 0:
            print(f"  -- {kw} 上下文 --")
            print("    ", h[max(0, i - 300): i + 300].replace("\n", " ")[:600])
            break
