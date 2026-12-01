"""查大学英语的人脸识别配置：采集时间点、加密参数、是否有弹题。"""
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

for spec in ("265654978:155650185", "265654978:155680948"):
    course = parse_course_spec(spec)
    for c in api.list_courses():
        if c.key == course.key:
            course = c
    chapters = api.list_chapters(course)
    print(f"\n=== {course.title} {course.key} | {len(chapters)} 章 ===")
    shown = 0
    found_face = 0
    for ch in chapters:
        if shown >= 6:
            break
        data = api.load_marg(course, ch)
        atts = data.get("attachments") or []
        vids = [a for a in atts if (a.get("property") or {}).get("module") == "insertvideo"]
        if not vids:
            continue
        shown += 1
        for a in vids:
            flist = a.get("randomFaceCaptureTimeList") or []
            rct = a.get("randomCaptureTime")
            fenc = a.get("videoFaceCaptureEnc")
            dur = a.get("attDuration")
            if flist or (rct and rct != 0) or fenc:
                found_face += 1
            print(
                f"  {ch.num} {ch.title[:18]:20s} dur={dur} "
                f"faceList={flist} randomCapture={rct} faceEnc={str(fenc)[:16]}"
            )
    print(f"  -> 本章样本里带人脸配置的: {found_face}/{shown}")
