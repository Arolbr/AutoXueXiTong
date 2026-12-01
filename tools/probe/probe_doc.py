"""探测文档任务点接口与测验页面内容。"""
from __future__ import annotations

import re
import sys
import time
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
print("school_id:", api.school_id)

course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
chapter = chapters[0]
jobs = api.get_jobs(course, chapter)
doc = next(j for j in jobs if j.kind == "document")

print("\n=== 文档 status ===")
st = s.get(
    f"https://mooc1.chaoxing.com/ananas/status/{doc.object_id}",
    params={"flag": "normal", "_dc": int(time.time() * 1000)},
    referer=api.study_url(course, chapter),
).text
print(st[:600])

print("\n=== 文档任务点尝试 ===")
for name, params in (
    ("document", {"jobid": doc.job_id, "knowledgeid": chapter.knowledge_id, "courseid": course.course_id,
                  "clazzid": course.clazz_id, "jtoken": "", "ut": "s", "cpi": course.cpi,
                  "enc": chapter.enc, "personId": course.cpi}),
    ("document_notoken", {"jobid": doc.job_id, "knowledgeid": chapter.knowledge_id, "courseid": course.course_id,
                          "clazzid": course.clazz_id, "ut": "s", "cpi": course.cpi, "enc": chapter.enc}),
):
    r = s.get("https://mooc1.chaoxing.com/ananas/job/document", params=params,
              referer=api.study_url(course, chapter))
    print(f"  {name}: {r.status_code} {(r.text or '')[:180]}")

print("\n=== 测验页内容 ===")
payload = api.fetch_work(course, next(j for j in jobs if j.kind == "quiz").job_id)
h = payload.get("html", "")
txt = re.sub(r"<(script|style).*?</\1>", " ", h, flags=re.S)
txt = re.sub(r"<[^>]+>", " ", txt)
txt = re.sub(r"\s+", " ", txt).strip()
print("纯文本:", txt[:500])
