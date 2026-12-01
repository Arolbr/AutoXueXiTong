"""测试文档任务点上报 + 测验页面拉取。"""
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
from superstar.quiz import parse_questions_html  # noqa: E402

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
chapter = chapters[0]
print("课程:", course.title, "school:", course.school_id, "enc:", chapter.enc)
jobs = api.get_jobs(course, chapter)

doc = next((j for j in jobs if j.kind == "document"), None)
if doc:
    print(f"\n文档任务点: {doc.title[:40]} jobid={doc.job_id}")
    ok = api.finish_document(course, chapter, doc)
    print("文档上报 ->", ok)

quiz = next((j for j in jobs if j.kind == "quiz"), None)
if quiz:
    print(f"\n测验: {quiz.title} workid={quiz.job_id} worktype={quiz.extra.get('worktype')}")
    payload = api.fetch_work(course, quiz.job_id)
    html = payload.get("html", "")
    print("页面长度:", len(html), "status:", payload.get("status"))
    (ROOT / "data" / "dump" / "work_page.html").write_text(html, encoding="utf-8", errors="ignore")
    qs = parse_questions_html(html)
    print("解析题数:", len(qs))
    for q in qs[:5]:
        print(f"  [{q.qtype}] {q.stem[:40]}  选项={[k for k, _ in q.options]}")
    import re
    for kw in ("questionLi", "TiMu", "mark_name", "workId", "答 案", "已提交", "answer"):
        print(f"   {kw}: {html.count(kw)}")
