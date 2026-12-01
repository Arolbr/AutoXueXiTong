"""核对：config.ini 里每个键是否都被 config.py 读取（防止"改了没生效"）。"""
from __future__ import annotations

import configparser
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"), strict=False)
cp.read(ROOT / "config.ini", encoding="utf-8-sig")
src = (ROOT / "superstar" / "config.py").read_text(encoding="utf-8")

missing: list[str] = []
total = 0
for sec in cp.sections():
    for key in cp[sec]:
        total += 1
        # config.py 里用 a.get("key") / t.get("key") 这类形式读取
        if f'"{key}"' not in src and f"'{key}'" not in src:
            missing.append(f"{sec}.{key}")

print(f"config.ini 共 {total} 个键")
print("未被代码读取:", missing if missing else "无（全部生效）")

# 反向：代码里读了但 ini 里没有的键
import re

keys_in_src = set(re.findall(r'\.get\("([a-z_0-9]+)"', src))
ini_keys = {k for s in cp.sections() for k in cp[s]}
extra = sorted(k for k in keys_in_src - ini_keys)
print("代码有默认值但 ini 没写的:", extra if extra else "无")
sys.exit(1 if missing else 0)
