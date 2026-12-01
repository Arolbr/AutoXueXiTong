"""用项目自己的 VideoPlayer 打开 study 页，看真实 URL 和 DOM。"""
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
print("目标 URL:", url[:150])

JS = """(()=>{
  let n=0, fr=[];
  function walk(doc,d){ if(d>5) return;
    try{
      doc.querySelectorAll('video').forEach(()=>n++);
      doc.querySelectorAll('iframe').forEach(f=>{ fr.push((f.src||'').slice(0,90)); try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){} });
    }catch(e){}
  }
  walk(document,0);
  const t=(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,120);
  return JSON.stringify({url:location.href.slice(0,110), videos:n, iframes:fr.slice(0,5), text:t});
})()"""

try:
    p = get_player(cfg, api)
    print("player 配置: headless=", cfg.video.headless, " port=", cfg.video.port,
          " profile=", cfg.video.profile_dir)
    p._navigate(url)
    time.sleep(16)
    print("\n[第一次] ", p._eval(JS, 15)[:500])

    # 等更久再看
    time.sleep(10)
    print("\n[再等10s]", p._eval(JS, 15)[:500])

    # 强制刷新一次
    print("\n刷新页面…")
    p._eval("location.reload()", 8)
    time.sleep(16)
    print("[刷新后] ", p._eval(JS, 15)[:500])
finally:
    close_player()
