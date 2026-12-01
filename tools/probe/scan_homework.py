"""批量扫课程，找哪门课有独立作业。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.homework import list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, cfg.storage.log_keep_days)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

N = int(sys.argv[1]) if len(sys.argv) > 1 else 8
courses = api.list_courses()[:N]
print(f"扫描前 {len(courses)} 门课的作业区\n")

try:
    player = get_player(cfg, api)
    for c in courses:
        try:
            items = list_homeworks(player, cfg, c)
            flat = " | ".join(i.text[:50] for i in items[:3]) if items else "无作业"
            print(f"{c.title[:22]:24s} {c.key:22s} 条数={len(items):2d}  {flat}")
        except Exception as exc:  # noqa: BLE001
            print(f"{c.title[:22]:24s} ERR {exc}")
finally:
    close_player()
