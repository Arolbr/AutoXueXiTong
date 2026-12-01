"""把 [ai] 里的 vision_* 拆成独立的 [vision] 段。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
p = ROOT / "config.ini"
lines = p.read_text(encoding="utf-8").splitlines()

out: list[str] = []
skip_block = False
in_ai = False
inserted = False

VISION_BLOCK = """
; ---------------------------------------------------------- 图片识别 ----
; 独立的图片识别接口（视觉模型），和上面的文本 AI 完全分开。
; 用途：题目里带图时——植物、动物、细胞、化学结构式、遗传系谱图、图表，
;      或者整道题被渲染成一张图——把截图发给它，由它读文字 + 看图内容后作答。
;
; ★ base_url / model / api_key 三个缺任何一个，usable 就是 False，
;   所有带图的题目一律跳过，不会瞎填。
;
; 常见组合（任选其一填写）：
;   通义千问 : https://dashscope.aliyuncs.com/compatible-mode/v1   qwen-vl-max
;   OpenAI   : https://api.openai.com/v1                          gpt-4o
;   智谱     : https://open.bigmodel.cn/api/paas/v4                glm-4v-plus
;   月之暗面 : https://api.moonshot.cn/v1                        moonshot-v1-vision
;   本地 ollama: http://127.0.0.1:11434/v1                       qwen2.5vl:7b
[vision]
base_url =
model =
api_key =
"""

for i, ln in enumerate(lines):
    s = ln.strip()
    if s == "[ai]":
        in_ai = True
        out.append(ln)
        continue
    if in_ai and s.startswith("[") and s.endswith("]"):
        # 离开 [ai] 段：先把 vision 段插进去
        if not inserted:
            out.append(VISION_BLOCK.rstrip("\n"))
            inserted = True
        in_ai = False
        out.append(ln)
        continue
    if in_ai and re.match(r"^(vision_enabled|vision_base_url|vision_model|vision_api_key)\s*=", s):
        continue
    if in_ai and ("图片题（题目里带图" in ln or "DeepSeek 端点不支持图片输入" in ln
                  or "所以图片题的解法是" in ln or "不配也能跑" in ln
                  or "任何 OpenAI 兼容的视觉接口都行" in ln or "通义千问 qwen-vl-max" in ln
                  or "OpenAI   gpt-4o" in ln or "智谱     glm-4v-plus" in ln
                  or "月之暗面 moonshot" in ln or "vision" in ln.lower() and "=" not in ln):
        continue
    out.append(ln)

if not inserted:
    out.append(VISION_BLOCK.rstrip("\n"))

p.write_text("\n".join(out) + "\n", encoding="utf-8", newline="")
print("config.ini 已拆分")

# 验证
import configparser

cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"), strict=False)
cp.read(p, encoding="utf-8-sig")
print("sections:", cp.sections())
if cp.has_section("vision"):
    print("vision:", {k: (v[:20] if v else "(空)") for k, v in cp["vision"].items()})
print("ai 里还有 vision 键吗:", [k for k in cp["ai"] if k.startswith("vision")] or "无")
