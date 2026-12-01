"""并发对比：串行 vs 4 路，同一个课程，测总吞吐。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.runner import Runner  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
CHAPTERS = int(sys.argv[2]) if len(sys.argv) > 2 else 8

cfg = load()
cfg.video.concurrency = N
cfg.course.max_chapters = CHAPTERS
cfg.course.course_ids = ["265649749:156224647"]
cfg.task.do_quiz = False
cfg.task.do_homework = False
cfg.task.do_document = False
cfg.runtime.print_report = False
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)

print(f"并发 {N} 路 | 倍速 {cfg.video.playback_rate}x | 扫描前 {CHAPTERS} 章")
t0 = time.time()
rep = Runner(cfg).run()
elapsed = time.time() - t0
c = rep.courses[0] if rep.courses else None
vids = c.video_done if c else 0
print(f"\n完成视频 {vids} 个，总耗时 {elapsed:.0f}s")
if vids:
    print(f"平均每个视频 {elapsed / vids:.0f}s")
