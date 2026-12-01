"""修复 config.ini 结构：[ai] 段头被粘在注释行后面导致整段失效。"""
from __future__ import annotations

import configparser
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
p = ROOT / "config.ini"
t = p.read_text(encoding="utf-8")

before = t

# 1) 段头粘连：AI ----[ai] -> 换行
t = re.sub(r"(AI ----)(\s*)\[ai\]", r"\1\n\n[ai]", t)
# 2) 兜底：所有 "----[xxx]" 形式
t = re.sub(r"(-{2,})(\[[a-z_]+\])", r"\1\n\n\2", t)

# 3) 模型名修正：deepseek-flash 不存在
t = t.replace("model = deepseek-flash", "model = deepseek-chat")

if t != before:
    p.write_text(t, encoding="utf-8", newline="")
    print("config.ini 已修复")
else:
    print("没有需要修的")

# 验证
cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
cp.read(p, encoding="utf-8-sig")
print("sections:", cp.sections())
print("ai 段键:", list(cp["ai"]) if cp.has_section("ai") else "缺失")
if cp.has_section("ai"):
    print("  model  =", cp["ai"].get("model"))
    key = cp["ai"].get("api_key", "")
    print("  api_key=", (key[:7] + "..." + key[-4:]) if key else "(空)")
    print("  accuracy=", cp["ai"].get("accuracy"))

sys.path.insert(0, str(ROOT))
from superstar.config import load  # noqa: E402

c = load()
print("\n代码读到的：")
print("  model   =", c.ai.model)
print("  api_key =", (c.ai.api_key[:7] + "..." + c.ai.api_key[-4:]) if c.ai.api_key else "(空)")
print("  usable  =", c.ai.usable)
