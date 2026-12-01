"""查大数据统计基础第 10.5 章：那些 document 到底是不是任务点。"""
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
chapters = api.list_chapters(course)
ch = next((c for c in chapters if c.num == "10.5"), chapters[-1])
print(f"章节 {ch.num} {ch.title} | job_count={ch.job_count}\n")

data = api.load_marg(course, ch)
for a in data.get("attachments") or []:
    prop = a.get("property") or {}
    mod = prop.get("module") if isinstance(prop, dict) else ""
    print(
        f"  type={str(a.get('type')):10s} module={str(mod):14s} "
        f"jobid={a.get('jobid')} obj={str(a.get('objectId'))[:20]} "
        f"isPassed={a.get('isPassed')} job={a.get('job')}"
    )

print("\nget_jobs 解析结果:")
for j in api.get_jobs(course, ch):
    print(f"  kind={j.kind:9s} jobid={j.job_id[:20]:20s} obj={str(j.object_id)[:20]} finished={j.finished}")
