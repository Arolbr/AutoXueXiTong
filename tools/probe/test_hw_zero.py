"""验证：现在 answerId=0 的作业也能直接做（服务端进页面时自动建记录）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import HomeworkItem, list_homeworks, run_homework_browser  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
cfg.video.profile_dir = ROOT / "data" / "chrome-profile-diag"
cfg.video.port = 9398
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

target = sys.argv[1] if len(sys.argv) > 1 else "56791085"
try:
    p = get_player(cfg, api)
    items = list_homeworks(p, cfg, course)
    item = next((i for i in items if i.work_id == target), None)
    if not item:
        print("没找到作业", target)
        sys.exit(1)
    print(f"作业 {item.title} workId={item.work_id} answerId={item.answer_id}")
    res = run_homework_browser(p, AIAnswerer(cfg), cfg, course, item)
    print(f"\n结果: 题数={res.total} 作答={res.answered} 达标={res.accepted} 提交={res.submitted}")
    print(" ", res.message)
finally:
    close_player()
