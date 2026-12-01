"""实测：浏览器阅读文档任务点。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
cfg.task.doc_read_seconds = int(sys.argv[1]) if len(sys.argv) > 1 else 60
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
chapter = chapters[0]
print("chapter:", chapter.title, "enc:", chapter.enc, "school:", api.school_id)

try:
    player = get_player(cfg, api)
    res = player.read_document(api.study_url(course, chapter), cfg.task.doc_read_seconds, "1.1 文档")
    print("\n结果:", res.ok, res.played, res.note)
finally:
    close_player()
