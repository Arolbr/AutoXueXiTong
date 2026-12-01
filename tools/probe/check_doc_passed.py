"""查课件任务点的服务端 isPassed 状态。"""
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

spec = sys.argv[1] if len(sys.argv) > 1 else "215212547:156636820"
idx = int(sys.argv[2]) if len(sys.argv) > 2 else 0
course = parse_course_spec(spec)
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[idx]
data = api.load_marg(course, ch)
print(f"章节 {ch.num} {ch.title} | 剩余任务点={ch.job_count}")
for a in data.get("attachments") or []:
    prop = a.get("property") or {}
    module = prop.get("module") if isinstance(prop, dict) else ""
    print(
        f"  module={str(module):12s} isPassed={a.get('isPassed')} "
        f"type={str(a.get('type')):9s} obj={str(a.get('objectId'))[:16]} "
        f"jobid={a.get('jobid')}"
    )
