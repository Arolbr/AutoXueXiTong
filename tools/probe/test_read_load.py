"""用项目自己的 _read() 测试：load() 修复后能否把 duration 拉出来。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649836:156224629")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[13]
url = api.study_url(course, ch)

try:
    p = get_player(cfg, api)
    p._navigate(url)
    for i in range(8):
        time.sleep(4)
        state = p._read(play=True, rate=2.0)
        vids = p._parse(state)
        brief = [
            {
                "t": v.get("t"),
                "d": v.get("d"),
                "r": v.get("ready"),
                "max": v.get("max"),
            }
            for v in vids
        ]
        print(f"[{(i+1)*4:2d}s] {brief}")

    print("\n最终 max ready =", max((v.get("ready", 0) for v in p._parse(p._read(True, 2.0))), default=-1))
finally:
    close_player()
