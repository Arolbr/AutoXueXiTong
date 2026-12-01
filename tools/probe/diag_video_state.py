"""看每个 video 的 readyState / networkState / src，确认 play() 为什么判定失败。"""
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

JS = """(()=>{
  const out=[];
  function walk(doc,d){ if(d>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{
        out.push({
          t:Math.round(v.currentTime), dur:Math.round(v.duration||0),
          ready:v.readyState, net:v.networkState, paused:v.paused,
          err: v.error? (v.error.code+':'+v.error.message) : '',
          src:(v.currentSrc||v.src||'').slice(-70)
        });
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return JSON.stringify(out);
})()"""

try:
    p = get_player(cfg, api)
    p._navigate(url)
    for i in range(5):
        time.sleep(5)
        raw = p._eval(JS, 15)
        print(f"[{(i+1)*5:2d}s] {str(raw)[:400]}")

    # 用 play() 同款判定
    state = p._read(play=True, rate=2.0)
    vids = p._parse(state)
    print("\n_parse 结果:", vids)
    print("max ready =", max((v.get('ready',0) for v in vids), default=-1))
finally:
    close_player()
