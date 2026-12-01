"""从 study 页拿到真实 doHomeWorkNew 地址，再直接打开取题。"""
from __future__ import annotations

import sys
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

course = parse_course_spec("265655217:156224686")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]
study = api.study_url(course, ch)
print(f"章节 {ch.num} {ch.title}")

try:
    player = get_player(cfg, api)
    player._navigate(study)
    import time

    time.sleep(18)
    real = player.chapter_quiz_url()
    print("真实测验地址:", (real or "(没找到)")[:160])
    if not real:
        sys.exit(1)

    data = player.extract_work(real)
    print(f"\n题数={data.get('n')} sel={data.get('sel')}")
    for q in (data.get("items") or [])[:5]:
        print(f"  [{q.get('type')}] {str(q.get('stem'))[:60]} 选项={len(q.get('opts') or [])}")
    print("\n页面:", player.page_text(160)[:160])
finally:
    close_player()
