"""验证修复：8x 下能否正确判定视频播完（不再误判停滞）。"""
from __future__ import annotations

import sys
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

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
idx = int(sys.argv[1]) if len(sys.argv) > 1 else 1
ch = chapters[idx]
print(f"章节: {ch.title} | 剩余任务点: {ch.job_count} | 倍速: {cfg.video.playback_rate}")

jobs = api.get_jobs(course, ch)
video = next((j for j in jobs if j.kind == "video"), None)
print("任务点:", [(j.kind, j.title[:22]) for j in jobs])
if not video:
    print("本节没有视频")
    sys.exit(0)

info = api.get_video_status(video.object_id, course.school_id)
dur = int(float(info.get("duration") or 0))
print(f"视频时长: {dur}s")

try:
    player = get_player(cfg, api)
    res = player.play(api.study_url(course, ch), dur, video.title)
    print(f"\n结果: ok={res.ok}  played={res.played:.0f}/{res.total:.0f}  {res.note}")
finally:
    close_player()
