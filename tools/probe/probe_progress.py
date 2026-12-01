"""查章节已学时长：进度有没有被服务端回退/清零。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar import endpoints as ep  # noqa: E402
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

r = s.get(
    ep.CHAPTER_PAGE,
    params={"courseid": course.course_id, "clazzid": course.clazz_id, "cpi": course.cpi},
    referer="https://i.chaoxing.com/",
)
html = r.text or ""

m = re.search(r"(\d+)\s*/\s*(\d+)", html[html.find("已完成") : html.find("已完成") + 200]) if "已完成" in html else None
print("课程总任务点:", m.group(0) if m else "未解析到")

starts = [mm.start() for mm in re.finditer('id="cur', html)]
print(f"\n章节节点 {len(starts)} 个，前 12 个：")
for i, st in enumerate(starts[:12]):
    block = html[st : st + 1200]
    kid = re.search(r'cur(\d+)', block)
    title = re.search(r'title="([^"]*)"', block)
    pct = re.search(r"width:\s*(\d+)%", block)
    jobs = re.search(r'knowledgeJobCount"\s+value="(\d+)"', block)
    tip = re.search(r"(\d+)\s*个待完成任务点", block)
    print(
        f"  {(title.group(1) if title else kid.group(1) if kid else '?')[:22]:24s}"
        f"进度={(pct.group(1) + '%') if pct else '?':>5}  "
        f"剩余任务点={jobs.group(1) if jobs else (tip.group(1) if tip else '?')}"
    )
