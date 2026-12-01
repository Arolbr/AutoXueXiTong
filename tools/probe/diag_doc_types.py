"""看有课件/测验的课程里，任务点 type 字段到底有哪些值。"""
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

for spec in ("265654978:155650185", "265655217:156224686", "215212547:156636820"):
    course = parse_course_spec(spec)
    for c in api.list_courses():
        if c.key == course.key:
            course = c
    print(f"\n=== {course.title} ({course.key}) ===")
    chapters = api.list_chapters(course)
    shown = 0
    for ch in chapters:
        if shown >= 4:
            break
        data = api.load_marg(course, ch)
        atts = data.get("attachments") or []
        if not atts:
            continue
        shown += 1
        print(f"  章节 {ch.num} {ch.title[:20]} -> {len(atts)} 个任务点")
        for a in atts:
            prop = a.get("property") or {}
            mod = prop.get("module") if isinstance(prop, dict) else ""
            t = str(a.get("type"))
            name = str(a.get("name"))[:36]
            print(f"    type={t:12s} module={str(mod):14s} {name}")
