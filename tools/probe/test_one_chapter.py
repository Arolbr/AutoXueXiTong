"""用完整章节流程测 1.7（2.6），验证服务端确认逻辑。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, run_chapter  # noqa: E402

NUM = sys.argv[1] if len(sys.argv) > 1 else "2.6"
cfg = load()
if len(sys.argv) > 2:
    cfg.video.playback_rate = float(sys.argv[2])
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
ch = next((c for c in chapters if c.num == NUM), None)
if not ch:
    print("找不到章节", NUM)
    sys.exit(1)
print(f"章节 {ch.num} {ch.title} | 剩余任务点={ch.job_count}")

try:
    res = run_chapter(api, AIAnswerer(cfg), cfg, course, ch)
    print("\n=== 结果 ===")
    for st in res.stats:
        print(f"  [{st.kind:9s}] ok={st.ok} skip={st.skipped} {st.title[:24]} | {st.note[:70]}")
    print(f"完成 {res.done}/{res.total}")
finally:
    close_player()

ch2 = next((c for c in api.list_chapters(course) if c.num == NUM), None)
if ch2:
    print(f"\n服务端状态: 剩余任务点={ch2.job_count} finished={ch2.finished}")
