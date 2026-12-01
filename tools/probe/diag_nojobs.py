"""诊断管理会计实务：为什么第 25-32 章取不到任务点。"""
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

course = parse_course_spec("265649836:156224629")
for c in api.list_courses():
    if c.key == course.key:
        course = c
print(f"课程 {course.title} | course_id={course.course_id} clazz={course.clazz_id} "
      f"cpi={course.cpi} person={course.person_id}")

chs = api.list_chapters(course)
print(f"共 {len(chs)} 章")
for ch in chs[:3] + chs[22:28]:
    print(f"  idx={ch.index} num={ch.num!r} kid={ch.knowledge_id} enc={str(ch.enc)[:16]!r} "
          f"jobs={ch.job_count} done={ch.finished} title={ch.title[:20]}")

print("\n=== 逐章试 mArg ===")
for ch in chs[22:28]:
    data = api.load_marg(course, ch)
    n = len(data.get("attachments") or []) if data else 0
    print(f"  {ch.num:8s} {ch.title[:18]:20s} mArg keys={list(data)[:4] if data else '空'} attachments={n}")
    if not data:
        # 直接看 cards 接口返回
        r = s.get(
            "https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
            params={"clazzid": course.clazz_id, "courseid": course.course_id,
                    "knowledgeid": ch.knowledge_id, "ut": "s",
                    "cpi": course.cpi or course.person_id, "v": "2025-0424-1038-3", "mooc2": 1},
            referer=api.study_url(course, ch),
        )
        body = r.text or ""
        txt = re.sub(r"<[^>]+>", " ", body)
        txt = re.sub(r"\s+", " ", txt).strip()
        print(f"      -> cards {r.status_code} len={len(body)} 文本={txt[:100]}")
        print(f"      -> 有 mArg: {'mArg' in body}  有 iframe: {'<iframe' in body}")
