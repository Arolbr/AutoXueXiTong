"""单独测 4.2 那个视频，看它为什么加载不出来。"""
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
  function walk(doc,d,p){ if(d>5) return;
    try{
      doc.querySelectorAll('video').forEach((v,i)=>{
        out.push({p:p+'#'+i, t:Math.round(v.currentTime), dur:Math.round(v.duration||0),
                  r:v.readyState, n:v.networkState, paused:v.paused,
                  err: v.error? (v.error.code+':'+(v.error.message||'').slice(0,40)):'',
                  reloaded: !!v.__reloaded});
      });
      doc.querySelectorAll('iframe').forEach((f,i)=>{try{f.contentDocument&&walk(f.contentDocument,d+1,p+'/f'+i)}catch(e){}});
    }catch(e){}
  }
  walk(document,0,'r');
  return JSON.stringify(out);
})()"""

try:
    p = get_player(cfg, api)
    p._navigate(url)
    time.sleep(3)
    # 手动多轮 load + play，观察 4.2 那个
    for i in range(10):
        time.sleep(4)
        st = p._read(play=True, rate=2.0)
        print(f"[{(i+1)*4:2d}s] {str(st)[:300]}")
finally:
    close_player()
