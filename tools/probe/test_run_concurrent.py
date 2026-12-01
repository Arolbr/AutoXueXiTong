"""并发实测：用 Runner 跑 2 章，concurrency=2，观察是否真并行。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.runner import Runner  # noqa: E402

cfg = load()
cfg.video.concurrency = 2
cfg.course.max_chapters = 6
cfg.course.course_ids = ["265649749:156224647"]
cfg.quiz.auto_submit = False          # 只测播放，不提交测验
cfg.task.do_quiz = False
cfg.task.do_homework = False
cfg.task.do_document = False
cfg.runtime.print_report = True
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)

print(f"并发={cfg.video.concurrency} 倍速={cfg.video.playback_rate} 章节上限={cfg.course.max_chapters}")
t0 = time.time()
rep = Runner(cfg).run()
print(f"\n总耗时 {time.time() - t0:.1f}s")
for c in rep.courses:
    print(f"  {c.title}: 章节 {c.chapters_done}/{c.chapters_total} 视频 {c.video_done} 用时 {c.elapsed}s")
