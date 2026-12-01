"""用浏览器看 antispider 验证页的 DOM：验证码图片、输入框、提交按钮。"""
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

try:
    p = get_player(cfg, api)
    p._navigate(url)
    time.sleep(14)
    print("当前 URL:", p._eval("location.href", 10)[:160])
    print("标题:", p._eval("document.title", 10)[:80])

    dump = p._eval("""(()=>{
      const out={imgs:[], inputs:[], forms:[], btns:[]};
      document.querySelectorAll('img').forEach(i=>{
        const src=(i.src||'');
        if(/verify|code|yzm|captcha|antispider/i.test(src+i.id+i.className))
          out.imgs.push({id:i.id, cls:(i.className||'').toString().slice(0,30),
                         src:src.slice(0,140), w:i.naturalWidth, h:i.naturalHeight});
      });
      document.querySelectorAll('input').forEach(i=>{
        out.inputs.push({id:i.id, name:i.name, type:i.type,
                         ph:i.placeholder||'', cls:(i.className||'').toString().slice(0,30)});
      });
      document.querySelectorAll('form').forEach(f=>{
        out.forms.push({action:f.action, method:f.method});
      });
      document.querySelectorAll('a,button,input[type=button],input[type=submit]').forEach(b=>{
        const t=(b.innerText||b.value||'').trim();
        if(t) out.btns.push({t:t.slice(0,14), oc:(b.getAttribute('onclick')||'').slice(0,50),
                             cls:(b.className||'').toString().slice(0,30)});
      });
      return JSON.stringify(out);
    })()""", 15)
    print("\nDOM 详情:")
    print(str(dump)[:1600])
finally:
    close_player()
