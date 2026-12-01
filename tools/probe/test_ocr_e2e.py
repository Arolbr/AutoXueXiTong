"""端到端验证：截图 -> OCR 还原乱码题干 -> DeepSeek 答题。"""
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

cfg = load()
cfg.runtime.dry_run = True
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

try:
    player = get_player(cfg, api)
    data = player.extract_work(api.study_url(course, ch))
    items = data.get("items") or []
    print(f"\n章节: {ch.title}  提取 {len(items)} 题\n")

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

    print("=== OCR 前（DOM 文本，带字体混淆）===")
    for i, q in enumerate(questions[:3], 1):
        print(f"  {i}. {q.stem[:64]}")

    shots = ocr_questions(questions, player, cfg)

    print("\n=== OCR 后（截图识别，真实字形）===")
    for i, q in enumerate(questions[:3], 1):
        flag = "OCR" if q.raw.get("ocr") else "原样"
        print(f"  {i}. [{flag}] {q.stem[:80]}")

    print("\n=== AI 作答 ===")
    answers = answer_questions(questions, AIAnswerer(cfg), cfg, player=player, shots=shots)
    for a in answers:
        print(f"  {a.question.qid} → {a.value or '(跳过)'}  {a.confidence:.2f} {a.source} "
              f"{'✓' if a.accepted else '✗'}")
finally:
    close_player()
