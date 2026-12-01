"""双路并发回归测试：完全用用户配置，只限制跑几章。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.runner import Runner  # noqa: E402

cfg = load()          # 原样读取用户配置，不改倍速/并发等
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)

print(f"配置: 倍速={cfg.video.playback_rate}x 并发={cfg.video.concurrency} "
      f"间隔={cfg.task.course_delay_min}-{cfg.task.course_delay_max}s")

# 只限制本次跑几章，其余全用配置值
cfg.course.max_chapters = int(sys.argv[1]) if len(sys.argv) > 1 else 16

t0 = time.time()
rep = Runner(cfg).run()
print(f"\n总耗时 {time.time() - t0:.0f}s")
for c in rep.courses:
    print(f"  {c.title}: 章节 {c.chapters_done}/{c.chapters_total} 视频 {c.video_done} "
          f"失败 {len(c.failed)} 用时 {c.elapsed}s")
    for f in c.failed[:5]:
        print("    ✗", f[:80])
