"""扫描全部课程，找含 document/work 任务点的课。"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

courses = api.list_courses()
print(f"共 {len(courses)} 门课程\n")

for course in courses:
    try:
        chs = api.list_chapters(course)
    except Exception as exc:  # noqa: BLE001
        print(f"{course.title[:24]:26s} 章节解析失败: {exc}")
        continue
    if not chs:
        continue
    cnt: Counter = Counter()
    for ch in chs[:12]:
        d = api.load_marg(course, ch)
        for a in d.get("attachments") or []:
            cnt[str(a.get("type"))] += 1
    tag = ",".join(f"{k}x{v}" for k, v in cnt.items()) or "无任务点"
    flag = "  <<< 有课件/测验" if cnt.get("document") or cnt.get("work") else ""
    print(f"{course.title[:24]:26s} {course.key:22s} {tag}{flag}")
