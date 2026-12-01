"""实测：完整跑一个章节（视频 + 文档 + 测验）。"""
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

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, cfg.storage.log_keep_days)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
idx = int(sys.argv[1]) if len(sys.argv) > 1 else 0
chapter = chapters[idx]
print(f"跑章节 {idx + 1}: {chapter.title}  待完成任务点={chapter.job_count}")

try:
    res = run_chapter(api, AIAnswerer(cfg), cfg, course, chapter)
    print("\n==== 章节结果 ====")
    for st in res.stats:
        print(f"  [{st.kind:9s}] ok={st.ok} skip={st.skipped}  {st.title[:26]}  {st.note[:80]}")
    print(f"完成 {res.done}/{res.total}")
finally:
    close_player()
