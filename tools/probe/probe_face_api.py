"""探测人脸采集相关接口：状态查询、上传入口、解绑。"""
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
course = parse_course_spec("265654978:155650185")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]
ref = api.study_url(course, ch)

BASE = "https://mooc1.chaoxing.com"
CANDIDATES = [
    ("GET", "/mooc-ans/course/face/status", {"clazzid": course.clazz_id, "courseid": course.course_id}),
    ("GET", "/mooc-ans/face/collect/status", {"clazzid": course.clazz_id}),
    ("GET", "/mooc-ans/work/face/status", {"clazzid": course.clazz_id}),
    ("GET", "/mooc-ans/course/faceCollectStatus", {"clazzid": course.clazz_id, "courseid": course.course_id}),
    ("GET", "/phone/course/face/status", {"clazzid": course.clazz_id}),
    ("GET", "/mooc-ans/face/queryFaceStatus", {"clazzid": course.clazz_id, "uid": s.uid}),
    ("POST", "/mooc-ans/face/saveFace", {"clazzid": course.clazz_id, "uid": s.uid}),
    ("POST", "/mooc-ans/course/faceCollect", {"clazzid": course.clazz_id, "courseid": course.course_id}),
]

print("探测人脸相关接口：\n")
for method, path, params in CANDIDATES:
    url = BASE + path
    try:
        if method == "GET":
            r = s.get(url, params=params, referer=ref, allow_redirects=False)
        else:
            r = s.post(url, data=params, referer=ref, allow_redirects=False)
        body = (r.text or "")[:150].replace("\n", " ")
        print(f"  {method:4s} {path:44s} -> {r.status_code}  {body[:110]}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {method:4s} {path:44s} -> ERR {exc}")

# 找章节页里的 face 相关 JS 逻辑
print("\n章节页里的 face JS：")
r = s.get(ref, referer=ref)
html = r.text or ""
import re

for m in re.finditer(r"[^\n]*(faceBlockEnter|faceCollect|faceCheck|checkFace|faceStatus)[^\n]*", html):
    line = m.group(0).strip()
    if len(line) > 10:
        print("  ", line[:180])
