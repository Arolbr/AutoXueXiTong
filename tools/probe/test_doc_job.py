"""测课件任务点（insertimage / insertdoc）能不能刷过。"""
from __future__ import annotations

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
from superstar.tasks import close_player, get_player, read_document  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

spec = sys.argv[1] if len(sys.argv) > 1 else "215212547:156636820"
chapter_idx = int(sys.argv[2]) if len(sys.argv) > 2 else 0
course = parse_course_spec(spec)
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[chapter_idx]
print(f"课程 {course.title} | 章节 {ch.num} {ch.title}")
print(f"doc_read_seconds = {cfg.task.doc_read_seconds}")

jobs = api.get_jobs(course, ch)
docs = [j for j in jobs if j.kind == "document"]
print(f"任务点 {len(jobs)} 个，其中课件 {len(docs)} 个\n")

try:
    for i, job in enumerate(docs, 1):
        print(f"--- 课件 {i}/{len(docs)}: {job.title[:30]} ---")
        st = read_document(api, cfg, course, ch, job)
        print(f"  结果: ok={st.ok} {st.note}")
        time.sleep(2)
        # 复查服务端
        data = api.load_marg(course, ch)
        for a in data.get("attachments") or []:
            if str(a.get("jobid")) == job.job_id:
                print(f"  服务端 isPassed={a.get('isPassed')}")
finally:
    close_player()
