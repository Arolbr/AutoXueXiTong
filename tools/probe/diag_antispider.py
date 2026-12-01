"""分析 antispiderShowVerify.ac 验证页：图片地址、提交表单。"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649836:156224629")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[13]
url = api.study_url(course, ch)

# requests 直接拿 antispider 页面
r = s.get(url, referer="https://mooc1.chaoxing.com/mycourse/studentcourse", allow_redirects=True)
print(f"最终 URL: {r.url[:160]}")
print(f"status={r.status_code} len={len(r.text or '')}")
body = r.text or ""

print("\n--- img ---")
for m in re.finditer(r"<img[^>]+>", body):
    t = m.group(0)
    if any(k in t.lower() for k in ("verify", "code", "yzm", "captcha")):
        print(" ", t[:220])

print("\n--- form ---")
for m in re.finditer(r"<form[^>]*>", body):
    print(" ", m.group(0)[:220])

print("\n--- input ---")
for m in re.finditer(r"<input[^>]+>", body):
    print(" ", m.group(0)[:180])

print("\n--- 提交相关 JS ---")
scripts = re.findall(r"<script[^>]*>(.*?)</script>", body, re.S)
for js in scripts:
    if any(k in js for k in ("ucode", "verify", "antispider", "verifyPng")):
        print(js.strip()[:1200])
        print("---")
