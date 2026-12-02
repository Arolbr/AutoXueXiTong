"""查 9 个作业的实际得分和错题。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import homework_url, list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

try:
    p = get_player(cfg, api)
    items = list_homeworks(p, cfg, course)
    print(f"共 {len(items)} 个作业\n")

    for it in items:
        p._navigate(homework_url(course, it))
        import time

        time.sleep(10)
        txt = p.page_text(600)
        # 找分数
        m = re.search(r"(\d+(?:\.\d+)?)\s*分", txt)
        score = m.group(1) if m else "?"
        print(f"{it.title[:22]:24s} answerId={it.answer_id:10s} 得分={score}")
        print(f"   页面片段: {txt[:180]}")
finally:
    close_player()
