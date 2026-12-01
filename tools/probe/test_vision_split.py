"""验证分流：纯文字题走文本 AI，带图题走图片识别接口（没配就跳过）。"""
from __future__ import annotations

import sys
from pathlib import Path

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
from superstar.vision import VisionAnswerer  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
ch = chapters[2]

print(f"图片识别接口: usable={cfg.vision.usable} missing={cfg.vision.missing}")

try:
    player = get_player(cfg, api)
    data = player.extract_work(api.study_url(course, ch))
    items = data.get("items") or []

    questions: list[Question] = []
    for i, it in enumerate(items, 1):
        stem = str(it.get("stem") or "")
        opts: list[tuple[str, str]] = []
        for j, o in enumerate(it.get("opts") or []):
            m = _OPT_SPLIT.match(str(o).strip())
            opts.append((m.group(1).upper(), m.group(2).strip()) if m else (chr(65 + j), str(o).strip()))
        questions.append(
            Question(
                qid=str(it.get("id") or i),
                qtype=detect_type(str(it.get("type") or "") + stem, len(opts)),
                stem=stem,
                options=opts,
                images=list(it.get("imgs") or []),
                rect=it.get("rect"),
            )
        )

    # 人为给第 1 题加一张假图，验证是否被分流到图片接口
    questions[0].images = [{"src": "fake.png", "w": 300, "h": 200}]
    print(f"\n共 {len(questions)} 题，其中第 1 题被标记为带图")

    shots = ocr_questions(questions, player, cfg)
    answers = answer_questions(
        questions, AIAnswerer(cfg), cfg, player=player, shots=shots, vision=VisionAnswerer(cfg)
    )
    print("\n=== 结果 ===")
    for a in answers:
        mark = "图题" if a.question.has_image else "文字"
        print(f"  [{mark}] {a.question.qid} → {a.value or '(跳过)'}  {a.confidence:.2f} {a.source}"
              f"  {a.reason[:50]}")
finally:
    close_player()
