"""查 video 的可见性、所在 iframe、src 完整性，判断是不是残留元素。"""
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
  function walk(doc, depth, path){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach((v,i)=>{
        const r=v.getBoundingClientRect();
        out.push({
          where: path+'#v'+i,
          t: Math.round(v.currentTime), dur: Math.round(v.duration||0),
          ready: v.readyState, net: v.networkState,
          visible: v.offsetParent !== null,
          w: Math.round(r.width), h: Math.round(r.height),
          hasSrc: !!v.src, srcLen: (v.src||'').length,
          srcHead: (v.src||'').slice(0,60),
          parentCls: (v.parentElement && v.parentElement.className || '').toString().slice(0,40)
        });
      });
      doc.querySelectorAll('iframe').forEach((f,i)=>{
        try{ if(f.contentDocument) walk(f.contentDocument, depth+1, path+'/f'+i+':'+(f.src||'').slice(0,50)); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,0,'root');
  return JSON.stringify(out, null, 1);
})()"""

try:
    p = get_player(cfg, api)
    p._navigate(url)
    time.sleep(18)
    print(p._eval(JS, 20)[:2500])
finally:
    close_player()
