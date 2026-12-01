"""诊断指定章节的任务点状态（isPassed / playTime / 类型）。"""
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

targets = sys.argv[1:] or ["1.4", "1.7"]
for ch in chapters:
    if ch.num not in targets:
        continue
    print(f"\n=== {ch.num} {ch.title} | 剩余任务点={ch.job_count} finished={ch.finished} ===")
    r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
              params={"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                      "ut": "s", "cpi": course.cpi, "v": "2025-0424-1038-3", "mooc2": 1},
              referer=api.study_url(course, ch))
    m = re.findall(r"mArg=\{(.*?)\};", (r.text or "").replace(" ", ""))
    if not m:
        print("  没有 mArg（页面结构不同或未开放）")
        continue
    data = json.loads("{" + m[0] + "}")
    atts = data.get("attachments") or []
    print(f"  任务点 {len(atts)} 个:")
    for a in atts:
        print(f"    type={a.get('type'):12s} isPassed={a.get('isPassed')} "
              f"playTime={a.get('playTime')} attDuration={a.get('attDuration')} "
              f"jobid={a.get('jobid')} name={str(a.get('name'))[:24]}")
        if a.get("otherInfo"):
            print(f"      otherInfo={str(a.get('otherInfo'))[:90]}")
