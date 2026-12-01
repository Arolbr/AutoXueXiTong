"""分析 9010 验证码页面：图片地址、提交方式。"""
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
ch = api.list_chapters(course)[24]
cpi = course.cpi or course.person_id
ref = api.study_url(course, ch)

r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
          params={"clazzid": course.clazz_id, "courseid": course.course_id,
                  "knowledgeid": ch.knowledge_id, "ut": "s", "cpi": cpi, "mooc2": 1},
          referer=ref)
body = r.text or ""
print(f"status={r.status_code} len={len(body)}")
print(f"响应头: {dict((k, v) for k, v in r.headers.items() if k.lower() in ('location','set-cookie','x-cache'))}")

# 抽 img / script / form
for m in re.finditer(r"<img[^>]+>", body):
    print("IMG:", m.group(0)[:200])
for m in re.finditer(r"<form[^>]*>", body):
    print("FORM:", m.group(0)[:200])
for m in re.finditer(r"<input[^>]+>", body):
    print("INPUT:", m.group(0)[:160])
print("\n--- 内联 JS（提交逻辑）---")
scripts = re.findall(r"<script[^>]*>(.*?)</script>", body, re.S)
for js in scripts:
    js = js.strip()
    if js and ("ucode" in js or "verify" in js or "yzm" in js or "ajax" in js):
        print(js[:900])
        print("...")
