"""从 work_dom.json 里提取题目区域结构。"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
d = json.loads((ROOT / "data" / "dump" / "work_dom.json").read_text(encoding="utf-8", errors="ignore"))
html = d.get("html", "")
print("path:", d.get("path"), "len:", len(html))

i = html.find("TiMu")
print("\n=== 首个 TiMu 起 2200 字符 ===")
print(re.sub(r"\s+", " ", html[max(0, i - 300): i + 2200]))

print("\n=== 关键 class 统计 ===")
for kw in ("TiMu", "mark_name", "answerBg", "option", "radio", "checkbox", "data", "questionId", "Zy_TItle", "clearfix"):
    print(f"  {kw:12s} {html.count(kw)}")

print("\n=== 选项标签样例 ===")
for m in list(re.finditer(r'<(?:li|a|div|label)[^>]*(?:answerBg|option|btn)[^>]*>', html))[:8]:
    print(" ", re.sub(r"\s+", " ", m.group(0))[:200])
