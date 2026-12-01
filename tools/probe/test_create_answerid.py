"""测试：直接 GET work/task（不带 answerId）能否让服务端创建答题记录。"""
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

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

cpi = course.cpi or course.person_id
# 项目六，answerId 一直是 0
wid = "56791085"
url = (
    f"https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId={course.course_id}"
    f"&classId={course.clazz_id}&cpi={cpi}&workId={wid}"
)
print("GET", url)
r = s.get(url, referer=f"https://mooc1.chaoxing.com/mooc2/work/list?courseId={course.course_id}&classId={course.clazz_id}&cpi={cpi}&ut=s")
print("status:", r.status_code, "len:", len(r.text or ""))
print("最终 URL:", r.url[:200])
body = r.text or ""
import re

m = re.search(r"answerId=(\d+)", body)
print("页面里 answerId:", m.group(1) if m else "(无)")
print("片段:", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))[:200])

# 再查作业列表里的 answerId
from superstar.homework import list_homeworks  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg.video.profile_dir = ROOT / "data" / "chrome-profile-diag"
cfg.video.port = 9396
from superstar.logger import setup  # noqa: E402

setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
try:
    p = get_player(cfg, api)
    for it in list_homeworks(p, cfg, course):
        if it.work_id == wid:
            print(f"\n复查: workId={wid} answerId={it.answer_id}  -> {'创建成功' if it.answer_id != '0' else '仍是 0'}")
finally:
    close_player()
