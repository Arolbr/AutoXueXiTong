"""探测独立作业板块（mooc2/work/list）。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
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

course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
enc = chapters[0].enc if chapters else ""
print("enc:", enc, "cpi:", course.cpi)

urls = [
    ("mooc2_work_list", "https://mooc1.chaoxing.com/mooc2/work/list",
     {"courseId": course.course_id, "classId": course.clazz_id, "cpi": course.cpi, "enc": enc}),
    ("mooc2_work_list2", "https://mooc1.chaoxing.com/mooc2/work/list",
     {"courseId": course.course_id, "classId": course.clazz_id, "cpi": course.cpi}),
    ("work_select", "https://mooc1.chaoxing.com/mooc-ans/work/selectWorkQuestionYiPiYue",
     {"courseId": course.course_id, "classId": course.clazz_id, "cpi": course.cpi, "enc": enc}),
]
for name, url, params in urls:
    try:
        r = s.get(url, params=params, referer="https://mooc1.chaoxing.com/")
        body = r.text or ""
        title = re.search(r"<title>(.*?)</title>", body, re.S)
        print(f"\n{name}: {r.status_code} {len(body)}B title={title.group(1).strip() if title else ''}")
        if r.status_code == 200 and len(body) > 2000:
            (ROOT / "data" / "dump" / f"{name}.html").write_text(body, encoding="utf-8", errors="ignore")
            for kw in ("作业", "workId", "未交", "已交", "截止"):
                print(f"   {kw}: {body.count(kw)}")
    except Exception as exc:  # noqa: BLE001
        print(f"{name}: ERROR {exc}")
