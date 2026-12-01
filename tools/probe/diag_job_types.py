"""列出课程每章的任务点类型，看课件/测试题有没有被识别。"""
from __future__ import annotations

import json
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
print(f"课程 {course.title} 共 {len(chapters)} 章")
print(f"开关: do_video={cfg.task.do_video} do_document={cfg.task.do_document} "
      f"do_quiz={cfg.task.do_quiz} do_homework={cfg.task.do_homework}")

show = 0
for ch in chapters:
    if show >= 8:
        break
    if ch.finished:
        continue
    data = api.load_marg(course, ch)
    atts = data.get("attachments") or []
    if not atts:
        continue
    show += 1
    print(f"\n=== {ch.num} {ch.title[:24]} | 剩余任务点={ch.job_count} ===")
    for a in atts:
        t = a.get("type")
        print(f"   type={str(t):12s} isPassed={a.get('isPassed')} "
              f"jobid={a.get('jobid')} objectId={str(a.get('objectId'))[:12]} "
              f"name={str(a.get('name'))[:26]}")
