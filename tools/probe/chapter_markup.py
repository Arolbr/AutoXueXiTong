"""打印一门有章节的课程页里前几个章节节点的完整结构。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "dump" / "courses"
name = sys.argv[1] if len(sys.argv) > 1 else "244776863_145334073.html"
h = (D / name).read_text(encoding="utf-8", errors="ignore")

print(f"=== {name} ({len(h)}B) ===")
for m in list(re.finditer(r'<div[^>]*class="[^"]*chapter_item[^"]*"[^>]*>', h))[:3]:
    seg = h[m.start(): m.start() + 900]
    print("\n--- 章节节点 ---")
    print(re.sub(r"\s+", " ", seg)[:900])

print("\n--- id=cur 的节点标签 ---")
for m in list(re.finditer(r'<div[^>]*id="cur\d+"[^>]*>', h))[:3]:
    print(" ", re.sub(r"\s+", " ", m.group(0))[:300])

print("\n--- 章节链接 ---")
for m in list(re.finditer(r'href="([^"]*studentstudy[^"]*)"', h))[:3]:
    print(" ", m.group(1)[:250])

print("\n--- 其它带 knowledgeid 的 href ---")
for m in list(re.finditer(r'href="([^"]{0,200})"', h)):
    u = m.group(1)
    if "knowledgeid" in u or "chapterId" in u:
        print(" ", u[:200])
