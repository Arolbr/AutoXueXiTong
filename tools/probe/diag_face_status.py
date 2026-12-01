"""查视频 status 接口和播放器页面里的人脸相关配置。"""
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

VREF = "https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2025-0725-1842"

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

# 对比两门课：大学英语（用户说有人脸）和大数据统计（已知没人脸）
for spec, label in (("265654978:155650185", "大学英语"), ("265649749:156224647", "大数据统计")):
    course = parse_course_spec(spec)
    for c in api.list_courses():
        if c.key == course.key:
            course = c
    chapters = api.list_chapters(course)
    ch = chapters[1] if len(chapters) > 1 else chapters[0]
    data = api.load_marg(course, ch)
    vid = next((a for a in (data.get("attachments") or [])
                if (a.get("property") or {}).get("module") == "insertvideo"), None)
    if not vid:
        continue
    obj = vid.get("objectId")
    st = s.get(f"https://mooc1.chaoxing.com/ananas/status/{obj}",
               params={"k": api.school_id, "flag": "normal", "ro": "0"}, referer=VREF).json()
    print(f"\n=== {label} / {ch.title[:20]} ===")
    print("  status 字段:", list(st))
    for k in st:
        if any(x in k.lower() for x in ("face", "capture", "random", "auth")):
            print(f"    {k} = {st[k]}")
    # mArg 里所有人脸相关字段
    for k in vid:
        if any(x in k.lower() for x in ("face", "capture", "random")):
            print(f"  mArg.{k} = {vid[k]}")
