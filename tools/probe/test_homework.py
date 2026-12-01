"""测试独立作业板块：列作业 + 提取题目。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import list_homeworks, run_homework_browser  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, cfg.storage.log_keep_days)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

spec = sys.argv[1] if len(sys.argv) > 1 else "244776863:145334073"
course = parse_course_spec(spec)
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
print("课程:", course.title, course.key)

try:
    player = get_player(cfg, api)
    items = list_homeworks(player, cfg, course)
    print(f"\n独立作业 {len(items)} 条:")
    for it in items:
        print("  -", it)
    for it in items[:2]:
        res = run_homework_browser(player, AIAnswerer(cfg), cfg, course, it)
        print(f"\n  作业 {it.work_id}: {res.message}")
        for a in res.answers[:6]:
            print("    ", a)
finally:
    close_player()
