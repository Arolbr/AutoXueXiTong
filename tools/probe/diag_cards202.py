"""看 cards 202 提示页面的具体内容，以及加 enc 参数后是否能过。"""
from __future__ import annotations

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
chs = api.list_chapters(course)
ch = chs[24]
cpi = course.cpi or course.person_id
ref = api.study_url(course, ch)
print(f"章节 {ch.num} {ch.title} kid={ch.knowledge_id} enc={ch.enc}")

BASE = {
    "clazzid": course.clazz_id, "courseid": course.course_id,
    "knowledgeid": ch.knowledge_id, "ut": "s", "cpi": cpi,
    "v": "2025-0424-1038-3", "mooc2": 1,
}

print("\n=== 1) 不带 enc ===")
r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards", params=BASE, referer=ref)
print(f"  {r.status_code} len={len(r.text or '')}")
body = r.text or ""
txt = re.sub(r"<script.*?</script>", " ", body, flags=re.S)
txt = re.sub(r"<style.*?</style>", " ", txt, flags=re.S)
txt = re.sub(r"<[^>]+>", " ", txt)
txt = re.sub(r"\s+", " ", txt).strip()
print("  可见文本:", txt[:300] or "(空)")
for kw in ("face", "verify", "扫码", "人脸", "APP", "验证", "无权限", "参数"):
    if kw in body:
        i = body.find(kw)
        print(f"  含[{kw}]: ...{re.sub(chr(10),' ',body[max(0,i-80):i+120])[:200]}")

print("\n=== 2) 带 enc ===")
p2 = dict(BASE)
p2["enc"] = ch.enc or ""
r2 = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards", params=p2, referer=ref)
print(f"  {r2.status_code} len={len(r2.text or '')}  mArg={'mArg' in (r2.text or '')}  iframe={'<iframe' in (r2.text or '')}")

print("\n=== 3) 带 num ===")
p3 = dict(BASE)
p3["num"] = ch.num
p3["isRedirect"] = "false"
p3["personId"] = cpi
r3 = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards", params=p3, referer=ref)
print(f"  {r3.status_code} len={len(r3.text or '')}  mArg={'mArg' in (r3.text or '')}  iframe={'<iframe' in (r3.text or '')}")

print("\n=== 4) 旧路径 mycourse/studentstudy 拿卡片 ===")
r4 = s.get("https://mooc1.chaoxing.com/mycourse/studentstudy",
           params={"chapterId": ch.knowledge_id, "courseId": course.course_id,
                   "clazzid": course.clazz_id, "enc": ch.enc, "cpi": cpi, "ut": "s"},
           referer="https://mooc1.chaoxing.com/mycourse/studentcourse")
print(f"  {r4.status_code} len={len(r4.text or '')} mArg={'mArg' in (r4.text or '')}")
