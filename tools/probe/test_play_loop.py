"""模拟 play() 的加载循环，逐次打印 _read 结果，找出为什么判定不通过。"""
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
from superstar.tasks import close_player, get_player  # noqa: E402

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

try:
    p = get_player(cfg, api)
    p._navigate(url)
    # 完全复刻 play() 的加载循环
    load_to = p.vcfg.load_timeout
    print(f"load_timeout = {load_to}")
    t0 = time.time()
    n = 0
    while time.time() - t0 < load_to:
        n += 1
        time.sleep(1.5)
        state = p._read(play=True, rate=2.0)
        vids = p._parse(state)
        ok = bool(vids) and (
            max((v.get("ready", 0) for v in vids), default=0) >= 2
            or any((v.get("d") or 0) > 0 for v in vids)
        )
        brief = [(v.get("t"), v.get("d"), v.get("ready")) for v in vids]
        print(f"  第{n:2d}轮 t={time.time()-t0:4.1f}s vids={len(vids)} {brief} 判定={ok}")
        if ok:
            print("  ✅ 判定通过")
            break
    else:
        print("  ❌ 超时未通过")
finally:
    close_player()
