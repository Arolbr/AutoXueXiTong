"""章节测验：用 doHomeWorkNew 构造作答页，看能否出题。"""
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
chapters = api.list_chapters(course)
ch = chapters[1]
jobs = api.get_jobs(course, ch)
quiz = next((j for j in jobs if j.kind == "quiz"), None)
if not quiz:
    print("没有测验")
    sys.exit(1)

raw_id = quiz.job_id.replace("work-", "")
cpi = course.cpi or course.person_id
print(f"章节 {ch.num} {ch.title} | workId={raw_id}")

urls = [
    ("dowork",
     f"https://mooc1.chaoxing.com/mooc-ans/work/doHomeWorkNew?courseId={course.course_id}"
     f"&workId={raw_id}&classId={course.clazz_id}&oldWorkId={raw_id}"
     f"&jobid=work-{raw_id}&api=1&isphone=false&ut=s&cpi={cpi}&knowledgeid={ch.knowledge_id}"),
    ("dowork2",
     f"https://mooc1.chaoxing.com/mooc-ans/work/doHomeWorkNew?courseId={course.course_id}"
     f"&workId={raw_id}&classId={course.clazz_id}&api=1&ut=s&cpi={cpi}"),
]

try:
    player = get_player(cfg, api)
    for name, u in urls:
        print(f"\n--- {name} ---")
        print("  ", u[:140])
        data = player.extract_work(u)
        n = data.get("n") or 0
        print(f"   题数={n} sel={data.get('sel')}")
        for q in (data.get("items") or [])[:3]:
            print(f"     [{q.get('type')}] {str(q.get('stem'))[:50]} 选项={len(q.get('opts') or [])}")
        if n:
            print("   页面:", player.page_text(120)[:120])
            break
finally:
    close_player()
