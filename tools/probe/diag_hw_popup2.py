"""用列表里的完整 URL 打开作业，dump 提交弹窗的真实按钮。"""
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
from superstar.homework import homework_url, list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
cfg.video.profile_dir = ROOT / "data" / "chrome-profile-diag"
cfg.video.port = 9404
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

WID = sys.argv[1] if len(sys.argv) > 1 else "56790885"

JS_POP = """(function(){
  const pops=[...document.querySelectorAll('[class*=pop],[class*=layer],[class*=dialog]')]
    .filter(e=>e.offsetParent!==null && /确认提交|未做完|确定/.test(e.innerText||''));
  if(!pops.length) return JSON.stringify({pop:'none'});
  const p=pops[0];
  const btns=[];
  p.querySelectorAll('a,button,input,div,span').forEach(e=>{
    const t=(e.innerText||e.value||'').trim();
    const oc=e.getAttribute('onclick');
    if(oc || (t && t.length<10)) btns.push({tag:e.tagName, t:t.slice(0,12), oc:(oc||'').slice(0,70), cls:(e.className||'').toString().slice(0,30)});
  });
  return JSON.stringify({pop:p.className, text:(p.innerText||'').replace(/\\s+/g,' ').slice(0,120), btns:btns.slice(0,10)});
})()"""

try:
    p = get_player(cfg, api)
    items = list_homeworks(p, cfg, course)
    item = next((i for i in items if i.work_id == WID), None)
    if not item:
        print("没找到", WID)
        sys.exit(1)
    print(f"作业 {item.title} answerId={item.answer_id}")
    u = homework_url(course, item)
    print("URL:", u[:150])
    p._navigate(u)
    time.sleep(13)
    print("页面:", p.page_text(140)[:140])

    print("\n主提交按钮:")
    print(p._eval("""(function(){
      const b=[...document.querySelectorAll('a,button')].find(x=>/^提交$/.test((x.innerText||'').trim()));
      if(!b) return 'none';
      return JSON.stringify({text:b.innerText.trim(), onclick:b.getAttribute('onclick'), cls:b.className});
    })()""", 12))

    # 填一题
    p._eval("(function(){const b=document.querySelector('.answerBg');if(b)b.click();return 1})()", 10)
    time.sleep(1)
    # 点提交
    p._eval("""(function(){const b=[...document.querySelectorAll('a,button')].find(x=>/^提交$/.test((x.innerText||'').trim()));if(b)b.click();return 1})()""", 10)
    time.sleep(3)
    print("\n弹窗:")
    print(p._eval(JS_POP, 15)[:1200])
finally:
    close_player()
