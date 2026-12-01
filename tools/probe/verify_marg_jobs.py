"""验证 mArg 解析：图片课件 / 文档 / 测验 是否都识别出来了。"""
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

for spec in ("215212547:156636820", "265655217:156224686", "265654978:155650185"):
    course = parse_course_spec(spec)
    for c in api.list_courses():
        if c.key == course.key:
            course = c
    chapters = api.list_chapters(course)
    if not chapters:
        continue
    print(f"\n=== {course.title[:24]} ===")
    shown = 0
    for ch in chapters:
        if shown >= 3:
            break
        jobs = api.get_jobs(course, ch)
        if not jobs:
            continue
        shown += 1
        print(f"  章节 {ch.num} {ch.title[:18]} -> {len(jobs)} 个")
        for j in jobs:
            mod = j.extra.get("module") if isinstance(j.extra, dict) else ""
            print(f"    kind={j.kind:9s} module={str(mod):12s} done={j.finished} {j.title[:30]}")
