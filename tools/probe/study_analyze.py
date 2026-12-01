"""分析 study 页里是否内嵌任务点数据。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "dump"
h = (D / (sys.argv[1] if len(sys.argv) > 1 else "study_page.html")).read_text(encoding="utf-8", errors="ignore")

print(f"len={len(h)}")
for kw in ("attachments", "dtoken", "jobid", "objectid", "jobtype", "video", "iframe", "cards", "mArg", "jobcount"):
    print(f"  {kw:14s} {h.count(kw)}")

print("\n=== iframe ===")
for m in re.finditer(r"<iframe[^>]*>", h):
    print(" ", re.sub(r"\s+", " ", m.group(0))[:320])

print("\n=== script 变量（mArg / att / job）===")
for m in re.finditer(r"var\s+(mArg|attachments|jobList|cards)\s*=\s*", h):
    i = m.start()
    print(" ", re.sub(r"\s+", " ", h[i:i + 900])[:900])

print("\n=== 含 dtoken/jobid 的片段 ===")
for kw in ("dtoken", "jobid", "objectid"):
    i = h.find(kw)
    if i > 0:
        print(f"-- {kw} --")
        print(" ", re.sub(r"\s+", " ", h[max(0, i - 400): i + 500])[:900])
        break
