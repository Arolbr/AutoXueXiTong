"""离线自测：不联网，验证解析器 / 加密 / 配置读取是否正常。

用法: python tools/selftest.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from superstar import config as cfg_mod  # noqa: E402
from superstar.ai import AIAnswerer, Question  # noqa: E402
from superstar.crypto import aes_decrypt, aes_encrypt  # noqa: E402
from superstar.quiz import build_submit_payload, detect_type, parse_questions_html  # noqa: E402

FAIL = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global FAIL
    if cond:
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


print("== 1. 配置 ==")
cfg = cfg_mod.load()
check("读取 config.ini", cfg.account.username != "")
check("accuracy 落在 0~1", 0 <= cfg.ai.accuracy <= 1, str(cfg.ai.accuracy))
check("endpoint 拼接", cfg.ai.endpoint.endswith("/chat/completions"), cfg.ai.endpoint)

print("== 2. AES 加解密 ==")
enc = aes_encrypt("062712lx")
check("加密非空且 base64", bool(enc) and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=" for c in enc), enc)
check("解密还原", aes_decrypt(enc) == "062712lx", aes_decrypt(enc))

print("== 3. 题型识别 ==")
check("单选", detect_type("1.(单选题)下列说法正确的是", 4) == "single")
check("多选", detect_type("(多选题)", 4) == "multiple")
check("判断", detect_type("(判断题)", 2) == "judge")
check("填空", detect_type("(填空题)", 0) == "fill")
check("简答", detect_type("(简答题)", 0) == "short")

print("== 4. HTML 题目解析 ==")
SAMPLE = """
<html><body>
<div class="questionLi" data="101">
  <h3 class="mark_name">1.<span>(单选题)</span> 下列哪个是 Python 的关键字？</h3>
  <ul class="mark_letter">
    <li><a>A、list</a></li>
    <li><a>B、def</a></li>
    <li><a>C、array</a></li>
    <li><a>D、printf</a></li>
  </ul>
</div>
<div class="questionLi" data="102">
  <h3 class="mark_name">2.<span>(多选题)</span> 下列属于 HTTP 方法的有？</h3>
  <ul class="mark_letter">
    <li><a>A、GET</a></li>
    <li><a>B、POST</a></li>
    <li><a>C、FETCH</a></li>
    <li><a>D、DELETE</a></li>
  </ul>
</div>
<div class="questionLi" data="103">
  <h3 class="mark_name">3.<span>(判断题)</span> TCP 是面向连接的协议。</h3>
</div>
</body></html>
"""
qs = parse_questions_html(SAMPLE)
check("解析出 3 题", len(qs) == 3, str(len(qs)))
if len(qs) == 3:
    check("q1 类型 single", qs[0].qtype == "single", qs[0].qtype)
    check("q1 4 个选项", len(qs[0].options) == 4, str(qs[0].options))
    check("q1 选项文本", qs[0].options[1][1] == "def", qs[0].options[1][1])
    check("q2 类型 multiple", qs[1].qtype == "multiple", qs[1].qtype)
    check("q3 类型 judge", qs[2].qtype == "judge", qs[2].qtype)
    check("题干已去掉题号", not qs[0].stem.startswith("1."), qs[0].stem)

print("== 5. AI 答案归一化 ==")
answerer = AIAnswerer(cfg)
q1 = Question(qid="1", qtype="single", stem="x", options=[("A", "a"), ("B", "b"), ("C", "c"), ("D", "d")])
check("单选去多余", answerer._normalize(q1, "B 因为...") == "B", answerer._normalize(q1, "B 因为..."))
q2 = Question(qid="2", qtype="multiple", stem="x", options=[("A", "a"), ("B", "b"), ("C", "c"), ("D", "d")])
check("多选排序去重", answerer._normalize(q2, "D,A,D") == "AD", answerer._normalize(q2, "D,A,D"))
q3 = Question(qid="3", qtype="judge", stem="x")
check("判断归一", answerer._normalize(q3, "√") == "正确", answerer._normalize(q3, "√"))
check("JSON 提取", AIAnswerer._extract_json('好的```json\n{"answer":"A","confidence":0.9}\n```') is not None)
check("JSON 提取裸对象", AIAnswerer._extract_json('{"answer":"A"}') == {"answer": "A"})
check("置信度百分比换算", abs(AIAnswerer._to_float(90, 0) - 0.9) < 1e-6)

print("== 6. 提交报文 ==")
from superstar.ai import Answer  # noqa: E402

ans = [
    Answer(question=q1, value="B", confidence=0.9, source="ai", accepted=True),
    Answer(question=q2, value="", confidence=0.2, source="ai", accepted=False),
    Answer(question=q3, value="正确", confidence=0.8, source="ai", accepted=True),
]
body = build_submit_payload(ans)
check("只收达标题", len(body["pairs"]) == 2, str(body["pairs"]))
check("json 格式", '"1": "B"' in body["json"], body["json"])
check("flat 格式", body["flat"].get("answer[0]") == "B", str(body["flat"]))

print()
print("失败项:", FAIL)
sys.exit(1 if FAIL else 0)
