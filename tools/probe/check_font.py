"""检查 work 题目里是否有字体加密、有哪些题型与选项结构。"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
d = json.loads((ROOT / "data" / "dump" / "work_dom2.json").read_text(encoding="utf-8", errors="ignore"))
items = d.get("items", [])
h = "\n".join(items)

print("题目数:", d.get("n"))
print("font-face:", h.count("font-face"))
print("font-cxsecret:", h.count("font-cxsecret"))
print("@font:", h.count("@font"))
print("题型:", sorted(set(re.findall(r"【(.{1,8})】", h))))
print("data 属性样例:", re.findall(r'class="TiMu[^"]*"\s+data="(\d+)"', h)[:6])

print("\n选项 class 集合:")
for c in sorted(set(re.findall(r'class="([A-Za-z_][A-Za-z0-9_ \-]{0,40})"', h)))[:25]:
    print("  ", c)

print("\n=== 第 1 题 Zy_TItle 文本 ===")
m = re.search(r'<div class="Zy_TItle.*?</div>\s*<div class="clearfix"', items[0], re.S) if items else None
if m:
    txt = re.sub(r"<[^>]+>", " ", m.group(0))
    print(re.sub(r"\s+", " ", txt)[:200])

print("\n=== 页面里是否有 ueditor 输入区 ===")
print("edui-editor:", h.count("edui-editor"), "| textarea:", h.count("<textarea"))

print("\n=== font 相关片段 ===")
i = h.find("font-cxsecret")
if i > 0:
    print(h[max(0, i - 200): i + 300])
