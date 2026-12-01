"""从已 dump 的课程列表页里提取课程链接与属性，用于校准解析器。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
f = ROOT / "data" / "dump" / (sys.argv[1] if len(sys.argv) > 1 else "courses_mooc2.html")
h = f.read_text(encoding="utf-8", errors="ignore")

print("=== href 含 courseId 的链接（去重前 8 条）===")
seen: set[str] = set()
for m in re.finditer(r'href="([^"]+)"', h):
    u = m.group(1)
    if "course" in u.lower() and u not in seen:
        seen.add(u)
        print(" ", u[:220])

print("\n=== div.course 卡片属性（前 3 个）===")
for m in list(re.finditer(r'<div class="course[^"]*"[^>]*>', h))[:3]:
    print(" ", m.group(0)[:250])

print("\n=== 卡片内部片段（第一个卡片 1500 字符）===")
m = re.search(r'<div class="course[^"]*"[^>]*>', h)
if m:
    print(h[m.start(): m.start() + 1500].replace("\n", " ")[:1400])
