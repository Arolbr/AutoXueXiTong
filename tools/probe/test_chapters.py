"""验证 list_chapters / get_jobs 对真实课程是否可用。"""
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

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
api.person_id = s.s.cookies.get("personId", "") or api.person_id

spec = sys.argv[1] if len(sys.argv) > 1 else "244776863:145334073"
course = parse_course_spec(spec, api.person_id)
assert course
# 补 cpi/title
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
print("课程:", course, "cpi:", course.cpi)

chapters = api.list_chapters(course)
for ch in chapters[:6]:
    print(f"  {ch.index + 1:>3}. [{ch.num:>5}] {ch.title[:30]:32s} kid={ch.knowledge_id} 待完成任务点={ch.job_count}")

if chapters:
    target = next((c for c in chapters if c.job_count > 0), chapters[0])
    print(f"\n拉取任务点: {target.title} (kid={target.knowledge_id}, enc={target.enc})")
    jobs = api.get_jobs(course, target)
    print(f"任务点 {len(jobs)} 个:")
    for j in jobs:
        print(f"  kind={j.kind:9s} jobid={j.job_id:12s} obj={j.object_id:14s} dur={j.duration:5d} "
              f"dtoken={j.dtoken[:24]:24s} done={j.finished} title={j.title[:24]}")
    if jobs:
        import json

        (ROOT / "data" / "dump" / "jobs_raw.json").write_text(
            json.dumps(jobs[0].extra.get("raw", {}), ensure_ascii=False, indent=2)[:20000], encoding="utf-8"
        )
