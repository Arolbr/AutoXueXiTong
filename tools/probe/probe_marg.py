"""试上游的 cards 参数组合，看能否拿到含 mArg 的页面。"""
from __future__ import annotations

import json
import re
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

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
ch = chapters[4]  # 1.3
print(f"课程 {course.title} | 章节 {ch.title} | cpi={course.cpi}")

base = "https://mooc1.chaoxing.com/mooc-ans/knowledge/cards"
combos = [
    ("upstream", {"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                  "ut": "s", "cpi": course.cpi, "v": "2025-0424-1038-3", "mooc2": 1}),
    ("upstream_noV", {"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                      "ut": "s", "cpi": course.cpi, "mooc2": 1}),
    ("with_num0", {"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                   "ut": "s", "cpi": course.cpi, "v": "2025-0424-1038-3", "mooc2": 1, "num": 0}),
]

for name, params in combos:
    r = s.get(base, params=params, referer=api.study_url(course, ch))
    body = r.text or ""
    has_marg = "mArg" in body
    print(f"\n[{name}] {r.status_code} {len(body)}B mArg={has_marg} iframe={body.count('<iframe')}")
    if has_marg:
        m = re.findall(r"mArg=\{(.*?)\};", body.replace(" ", ""))
        print("  mArg 片段:", (m[0][:200] if m else "?"))
        (ROOT / "data" / "dump" / "cards_marg.html").write_text(body, encoding="utf-8", errors="ignore")
        break
    else:
        print("  开头:", body[:120].replace("\n", " "))
