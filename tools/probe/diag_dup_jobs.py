"""查章节 14/15/16 到底有哪些任务点，确认是否重复挂载同一个视频。"""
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
course = parse_course_spec("265649836:156224629")
for c in api.list_courses():
    if c.key == course.key:
        course = c

chs = api.list_chapters(course)
for idx in (13, 14, 15):
    ch = chs[idx]
    data = api.load_marg(course, ch)
    atts = data.get("attachments") or []
    print(f"\n=== 章节 {ch.num} {ch.title[:20]} kid={ch.knowledge_id} ===")
    print(f"    mArg attachments: {len(atts)} 个")
    for a in atts:
        prop = a.get("property") or {}
        mod = prop.get("module") if isinstance(prop, dict) else ""
        name = a.get("name") or prop.get("name") or ""
        print(f"      module={str(mod):14s} jobid={str(a.get('jobid')):18s} "
              f"obj={str(a.get('objectId'))[:14]:14s} passed={a.get('isPassed')} name={str(name)[:26]}")

    print("    get_jobs 结果:")
    for j in api.get_jobs(course, ch):
        print(f"      kind={j.kind:8s} jobid={j.job_id:18s} obj={str(j.object_id)[:14]:14s} "
              f"done={j.finished} title={j.title[:30]}")
