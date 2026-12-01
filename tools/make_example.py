"""从修好的 config.ini 重新生成脱敏模板 config.example.ini。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
src = ROOT / "config.ini"
dst = ROOT / "config.example.ini"

t = src.read_text(encoding="utf-8")
t = re.sub(r"(?m)^username = .*$", "username = YOUR_PHONE_OR_ID", t)
t = re.sub(r"(?m)^password = .*$", "password = YOUR_PASSWORD", t)
t = re.sub(r"(?m)^cookie = .*$", "cookie =", t)
t = re.sub(r"(?m)^api_key =.*$", "api_key = sk-xxxxxxxxxxxxxxxx", t)

dst.write_text(t, encoding="utf-8", newline="")
print("example 已重新生成:", len(t.splitlines()), "行")

# 校验：example 里不能出现真实凭据
bad = [ln for ln in t.splitlines() if "15187744194" in ln or "062712lx" in ln or "sk-e27ef" in ln]
print("残留真实凭据:", bad or "无")
