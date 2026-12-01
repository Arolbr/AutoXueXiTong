"""遍历账号下的课程，统计每门课的章节数量，找出真正有章节的课并保存 HTML。"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar import endpoints as ep  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

OUT = ROOT / "data" / "dump" / "courses"
OUT.mkdir(parents=True, exist_ok=True)

LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 12

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

from superstar.api import ChaoxingAPI  # noqa: E402

api = ChaoxingAPI(s, cfg)
courses = api.list_courses()
print(f"\n共 {len(courses)} 门，检查前 {LIMIT} 门\n")

best: list[tuple] = []
for i, c in enumerate(courses[:LIMIT], 1):
    try:
        r = s.get(
            ep.CHAPTER_PAGE,
            params={
                "courseid": c.course_id,
                "clazzid": c.clazz_id,
                "cpi": c.cpi or c.person_id,
                "t": int(time.time() * 1000),
            },
            referer="https://i.chaoxing.com/",
        )
        h = r.text or ""
        cur = len(re.findall(r'id="cur\d+"', h))
        items = h.count("chapter_item")
        m = re.search(r"已完成任务点:\s*(?:<[^>]+>)?\s*(\d+)\s*(?:</[^>]+>)?\s*/\s*(\d+)", h)
        prog = f"{m.group(1)}/{m.group(2)}" if m else "?"
        print(f"{i:>2}. {c.title[:26]:28s} 章节节点={cur:3d} chapter_item={items:2d} 任务点={prog}")
        if cur > 0:
            best.append((c, h, cur))
            (OUT / f"{c.course_id}_{c.clazz_id}.html").write_text(h, encoding="utf-8", errors="ignore")
    except Exception as exc:  # noqa: BLE001
        print(f"{i:>2}. {c.title[:26]:28s} ERROR {exc}")
    time.sleep(1.0)

print(f"\n有章节的课程: {len(best)}")
for c, _, n in best[:5]:
    print("  ", c.title, c.key, n)
