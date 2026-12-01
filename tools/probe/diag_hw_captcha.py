"""诊断：提交作业时弹出的验证码长什么样、怎么填。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import list_homeworks, homework_url  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
cfg.video.profile_dir = ROOT / "data" / "chrome-profile-diag"
cfg.video.port = 9401
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

wid = sys.argv[1] if len(sys.argv) > 1 else "56790936"

JS_POP = """(()=>{
  const pops=[...document.querySelectorAll('[class*=pop],[class*=layer],[class*=dialog],[class*=win],[class*=verify]')]
    .filter(e=>{const t=(e.innerText||'').trim(); return t && t.length<300 && e.offsetParent!==null;})
    .map(e=>({c:(e.className||'').toString().slice(0,50), t:(e.innerText||'').replace(/\\s+/g,' ').slice(0,160)}))
    .slice(0,10);
  const imgs=[...document.querySelectorAll('img')]
    .filter(i=>/verify|code|captcha/i.test((i.src||'')+(i.id||'')+(i.className||'')))
    .map(i=>({id:i.id, cls:(i.className||'').toString().slice(0,30), src:(i.src||'').slice(0,150),
              w:i.naturalWidth, h:i.naturalHeight,
              rect:(()=>{const r=i.getBoundingClientRect();return {x:Math.round(r.left),y:Math.round(r.top),w:Math.round(r.width),h:Math.round(r.height)}})()}));
  const inputs=[...document.querySelectorAll('input')]
    .filter(i=>/verify|code|captcha/i.test((i.id||'')+(i.name||'')+(i.className||'')))
    .map(i=>({id:i.id,name:i.name,cls:(i.className||'').toString().slice(0,30),ph:i.placeholder||''}));
  return JSON.stringify({pops:pops, imgs:imgs, inputs:inputs});
})()"""

try:
    p = get_player(cfg, api)
    items = list_homeworks(p, cfg, course)
    item = next((i for i in items if i.work_id == wid), None)
    if not item:
        print("没找到", wid)
        sys.exit(1)
    print(f"作业 {item.title}")
    p._navigate(homework_url(course, item))
    time.sleep(12)

    # 随便填一道题，够触发提交
    p._eval("""(()=>{
      const bg=document.querySelector('.answerBg');
      if(bg) bg.click();
      return 1;
    })()""", 10)
    time.sleep(1)

    print("点提交前:", p._eval(JS_POP, 12)[:400])
    p._eval("""(()=>{
      const b=[...document.querySelectorAll('a,button')].find(x=>/^提交$/.test((x.innerText||'').trim()));
      if(b) b.click();
      return 1;
    })()""", 10)
    time.sleep(3)
    print("\n点提交后:")
    print(p._eval(JS_POP, 15)[:1500])
finally:
    close_player()
