"""验证完整作业流程：提取 -> AI -> 填写 -> 点提交看弹窗（不确认，不真交）。"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import requests
import websocket

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer, Question  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.quiz import _OPT_SPLIT, answer_questions, detect_type, ocr_questions  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9375
TARGET = (
    "https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId=265649749"
    "&classId=156224647&cpi=582703109&workId=56791306"
    "&answerId=56312017&enc=653ccbeb7ddf7896974eed70571dc1a4"
)

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
cookies = {c.name: c.value for c in s.s.cookies}

player = get_player(cfg, api)
data = player.extract_work(TARGET)
items = data.get("items") or []
print(f"提取 {len(items)} 题")

questions = []
for i, it in enumerate(items, 1):
    stem = str(it.get("stem") or "")
    opts = []
    for j, o in enumerate(it.get("opts") or []):
        m = _OPT_SPLIT.match(str(o).strip())
        opts.append((m.group(1).upper(), m.group(2).strip()) if m else (chr(65 + j), str(o).strip()))
    questions.append(Question(qid=str(it.get("id") or i),
                              qtype=detect_type(str(it.get("type") or "") + stem, len(opts)),
                              stem=stem, options=opts,
                              images=list(it.get("imgs") or []), rect=it.get("rect")))

shots = ocr_questions(questions, player, cfg)
answers = answer_questions(questions, AIAnswerer(cfg), cfg, player=player, shots=shots)

pairs = []
for a in answers:
    if not (a.accepted and a.value):
        continue
    q = a.question
    if q.qtype in ("single", "multiple"):
        pairs.append({"qid": q.qid, "letters": list(a.value)})
    elif q.qtype == "judge":
        pairs.append({"qid": q.qid, "letters": [], "match": a.value})

filled = player.fill_answers(pairs)
print("填写结果:", json.dumps(filled, ensure_ascii=False)[:400])
print("填写后页面片段:", player.page_text(160))

# 只点提交，不点确定
sub = player.submit_page(confirm=True)
print("\n点提交:", json.dumps(sub, ensure_ascii=False)[:300])
time.sleep(2)
print("弹窗/页面文本:", player.page_text(300))

close_player()
