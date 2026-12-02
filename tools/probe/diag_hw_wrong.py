"""逐题提取「我的答案 / 正确答案」，定位错题和空题。"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import homework_url, list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

JS = """(()=>{
  const out=[];
  document.querySelectorAll('.questionLi, .TiMu').forEach((el, idx)=>{
    const t = (el.innerText||'').replace(/\\s+/g,' ').trim();
    const mine = t.match(/我的答案[:：]\\s*([^ ]{0,20})/);
    const right = t.match(/正确答案[:：]\\s*([^ ]{0,20})/);
    const sco = t.match(/(\\d+)\\s*分/);
    const stem = t.slice(0, 70);
    out.push({
      i: idx+1,
      mine: mine? mine[1] : '',
      right: right? right[1] : '',
      score: sco? sco[1] : '',
      stem: stem
    });
  });
  return JSON.stringify(out);
})()"""

targets = sys.argv[1:] if len(sys.argv) > 1 else ["56791045", "56790936"]

try:
    p = get_player(cfg, api)
    items = list_homeworks(p, cfg, course)
    byid = {i.work_id: i for i in items}
    for wid in targets:
        it = byid.get(wid)
        if not it:
            print(f"{wid}: 没找到")
            continue
        p._navigate(homework_url(course, it))
        time.sleep(11)
        raw = p._eval(JS, 15)
        print(f"\n===== {it.title} (workId={wid}) =====")
        try:
            rows = __import__("json").loads(raw) if raw else []
        except ValueError:
            rows = []
        if not rows:
            print("  没解析到题目，页面:", p.page_text(150)[:150])
            continue
        for r in rows:
            mark = "✅" if r["mine"] == r["right"] and r["mine"] else "❌"
            print(f"  {mark} 第{r['i']}题 ({r['score']}分) 我的={r['mine']!r:8s} 正确={r['right']!r:8s} | {r['stem'][:56]}")
finally:
    close_player()
