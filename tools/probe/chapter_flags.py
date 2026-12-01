"""统计课程页里的完成标记与 enc，确认章节完成状态怎么判断。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "dump" / "courses"
name = sys.argv[1] if len(sys.argv) > 1 else "244776863_145334073.html"
h = (D / name).read_text(encoding="utf-8", errors="ignore")

for kw in ("Completed", "icon_", "jobcount", "任务点", "finished", "pass", "enc", "catalog_sbar", "chapter_Thats_bnt"):
    print(f"{kw:16s} {h.count(kw)}")

m = re.search(r'id="enc"\s+value="([^"]*)"', h)
print("\nenc =", m.group(1) if m else "未找到")

print("\n=== 含 Completed 的片段 ===")
for m in list(re.finditer(r'Completed', h))[:3]:
    print(re.sub(r"\s+", " ", h[max(0, m.start() - 300): m.start() + 300])[:600])
    print("-" * 60)

print("\n=== 一个完整章节节点（到下一个 chapter_item 截止）===")
m = re.search(r'<div class="chapter_item" id="cur\d+".*?(?=<div class="chapter_item"|<div class="chapter_)', h, re.S)
if m:
    print(re.sub(r"\s+", " ", m.group(0))[:1600])
