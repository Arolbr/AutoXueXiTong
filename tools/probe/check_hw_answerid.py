"""用独立 profile 复跑 list_homeworks，确认 answerId 是否已被服务端创建。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
# 用独立 profile / 端口，避免和正在跑的 run 进程抢
cfg.video.profile_dir = ROOT / "data" / "chrome-profile-diag"
cfg.video.port = 9395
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
    print(f"\n共 {len(items)} 条：")
    for it in items:
        print(f"  workId={it.work_id:10s} answerId={it.answer_id:10s} {it.text[:56]}")
finally:
    close_player()
