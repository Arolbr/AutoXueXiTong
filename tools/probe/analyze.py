"""分析 dump 下来的 HTML：找章节数据来源、接口路径、脚本。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
name = sys.argv[1] if len(sys.argv) > 1 else "stucoursemiddle.html"
h = (ROOT / "data" / "dump" / name).read_text(encoding="utf-8", errors="ignore")

print(f"=== {name} ({len(h)} chars) ===")

for kw in ("zsd", "zj", "nav_content", "stuNavigationList"):
    i = h.find(kw)
    print(f"\n--- 关键词 {kw} @ {i} ---")
    if i > 0:
        print(h[max(0, i - 800): i + 400].replace("\n", " ")[:1100])

print("\n=== 页面内 script src ===")
for m in re.finditer(r'<script[^>]*src="([^"]+)"', h):
    print(" ", m.group(1)[:160])

print("\n=== 页面内出现的路径 ===")
paths = sorted(set(re.findall(r'["\'](/(?:mooc2?-ans|mycourse|knowledge|work|visit)[a-zA-Z0-9_\-/\.]*)["\']', h)))
for p in paths[:40]:
    print(" ", p)

print("\n=== ajax / url: 行 ===")
for m in re.finditer(r'(?:url|href|ajax)[^\n]{0,160}', h):
    line = m.group(0).strip()
    if "http" in line or "st" in line:
        print(" ", line[:180])
