"""并发实测：两路视频同时播放 vs 串行。"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.browser import VideoPlayer  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)

# 找两个还没做完、且有视频的章节
targets = []
for ch in chapters:
    if len(targets) >= 2:
        break
    if ch.finished or ch.job_count == 0:
        continue
    try:
        jobs = api.get_jobs(course, ch)
    except Exception:  # noqa: BLE001
        continue
    vid = next((j for j in jobs if j.kind == "video"), None)
    if vid:
        info = api.get_video_status(vid.object_id, course.school_id)
        dur = int(float(info.get("duration") or 0))
        if dur > 0:
            targets.append((ch, vid, dur))

if len(targets) < 2:
    print("找不到两个可测的视频章节")
    sys.exit(1)

print("并发测试目标：")
for ch, v, d in targets:
    print(f"  {ch.title[:26]:28s} {d}s")
print(f"倍速: {cfg.video.playback_rate}x\n")

cookies = {c.name: c.value for c in s.s.cookies}
results: dict[int, object] = {}


def run_one(i: int, ch, vid, dur):
    p = VideoPlayer(cfg, cookies, port=9370 + i,
                    profile_dir=ROOT / "data" / f"chrome-profile-{i}", label=f"P{i + 1}")
    t0 = time.time()
    try:
        p.start()
        results[i] = p.play(api.study_url(course, ch), dur, vid.title, show_progress=False)
    except Exception as exc:  # noqa: BLE001
        results[i] = f"ERR {exc}"
    finally:
        try:
            p.close()
        except Exception:  # noqa: BLE001
            pass
    results[f"t{i}"] = round(time.time() - t0, 1)


t0 = time.time()
threads = [threading.Thread(target=run_one, args=(i, ch, v, d)) for i, (ch, v, d) in enumerate(targets)]
for t in threads:
    t.start()
for t in threads:
    t.join()
total = time.time() - t0

print("\n=== 并发结果 ===")
for i, (ch, v, d) in enumerate(targets):
    r = results.get(i)
    ok = getattr(r, "ok", None)
    note = getattr(r, "note", str(r))
    print(f"  P{i + 1} {ch.title[:20]:22s} ok={ok} 耗时={results.get(f't{i}')}s  {note}")
print(f"\n总耗时: {total:.1f}s（串行预计约 {sum(d for _, _, d in targets) / cfg.video.playback_rate:.0f}s）")
