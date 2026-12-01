"""测试：用 captcha.solve 解 antispider 风控，看 study 页能否恢复。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.captcha import solve  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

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
ref = "https://mooc1.chaoxing.com/mycourse/studentcourse"


def probe() -> tuple[int, str]:
    r = s.get(url, referer=ref, allow_redirects=False)
    loc = r.headers.get("Location") or ""
    return r.status_code, loc


code, loc = probe()
print(f"[初始] study -> {code}  Location={loc[:100]}")
if code == 200:
    print("  已经是正常页，无需验证")
    sys.exit(0)

print("\n调用 captcha.solve …")
ok = solve(s, url)
print("solve 返回:", ok)

time.sleep(2)
code2, loc2 = probe()
print(f"\n[复查] study -> {code2}  Location={loc2[:100]}")
if code2 == 200:
    print("  ✅ 风控已解除，study 页正常")
else:
    print("  ❌ 仍被拦截")
    # 看一次完整响应体里是不是还有验证码
    r = s.get(url, referer=ref)
    print("  最终 URL:", r.url[:120])
    body = r.text or ""
    print("  含 ucode:", "ucode" in body, "| 含 video:", "video" in body.lower())
