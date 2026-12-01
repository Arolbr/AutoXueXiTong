"""验证图片链路：题目提取带 imgs/rect，截图能出图。"""
from __future__ import annotations

import base64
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
setup(cfg.storage.log_dir, "DEBUG", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
ch = chapters[2]  # 2.1
print("章节:", ch.title)

try:
    player = get_player(cfg, api)
    data = player.extract_work(api.study_url(course, ch))
    items = data.get("items") or []
    print(f"\n提取 {len(items)} 题")
    for i, it in enumerate(items[:6]):
        print(f"  {i + 1}. [{it.get('type')}] 图={len(it.get('imgs') or [])} rect={it.get('rect')} {it['stem'][:36]}")

    outdir = ROOT / "data" / "dump"
    outdir.mkdir(parents=True, exist_ok=True)
    for idx in (0, 1):
        b64 = player.screenshot_question(idx)
        if b64:
            path = outdir / f"q{idx + 1}.png"
            path.write_bytes(base64.b64decode(b64))
            print(f"\n第 {idx + 1} 题截图: {len(b64) // 1024} KB -> {path}")
        else:
            print(f"\n第 {idx + 1} 题截图失败")
finally:
    close_player()
