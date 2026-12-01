"""单独诊断第 2 题：截图 + OCR 全文 + AI 原始回答。"""
from __future__ import annotations

import json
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
from superstar.ocr import get_ocr  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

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

try:
    player = get_player(cfg, api)
    data = player.extract_work(api.study_url(course, ch))
    items = data.get("items") or []
    idx = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    it = items[idx]
    print(f"题 {idx + 1} DOM 文本: {it.get('stem')[:100]}")
    print(f"rect: {it.get('rect')}")

    b64 = player.screenshot_question(idx)
    print(f"截图: {len(b64) // 1024} KB")
    (ROOT / "data" / "dump" / f"diag{idx}.png").write_bytes(__import__("base64").b64decode(b64))

    text = get_ocr(True).recognize(b64)
    print(f"\nOCR 全文 ({len(text)} 字):\n{text}")

    q = Question(qid="x", qtype="fill", stem=text[:1500])
    ans = AIAnswerer(cfg).answer(q)
    print(f"\nAI: {ans.value!r}  {ans.confidence:.2f}  {ans.reason}")
finally:
    close_player()
