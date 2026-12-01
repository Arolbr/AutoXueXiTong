"""点「填写答案」后 UEditor 是否出现，能否写入。"""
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
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265655217:156224686")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]
study = api.study_url(course, ch)

try:
    player = get_player(cfg, api)
    player._navigate(study)
    time.sleep(18)
    real = player.chapter_quiz_url()
    print("测验地址:", (real or "")[:120])
    if not real:
        sys.exit(1)

    # 在该 frame 里操作
    ctx = player.find_frame_ctx("doHomeWorkNew", timeout=20)
    print("frame ctx:", ctx)
    if not ctx:
        sys.exit(1)

    before = player.eval_in_ctx(ctx, "document.querySelectorAll('.edui-editor').length", 10)
    print("点击前 editor 数:", before)

    # 点所有「填写答案」
    clicked = player.eval_in_ctx(ctx, """(()=>{
      let n=0;
      document.querySelectorAll('a,button,span,div').forEach(b=>{
        const t=(b.innerText||'').replace(/\\s+/g,'').trim();
        if(t && t.length<12 && /填写答案|单击此处|开始作答/.test(t)){ try{ b.click(); n++; }catch(e){} }
      });
      return n;
    })()""", 10)
    print("点击「填写答案」:", clicked)
    time.sleep(2)

    after = player.eval_in_ctx(ctx, """(()=>{
      const eds=document.querySelectorAll('.edui-editor');
      return JSON.stringify({editors:eds.length, ids:[...eds].map(e=>e.id).slice(0,6)});
    })()""", 10)
    print("点击后:", after)

    # 尝试写入
    if '"editors":0' not in after:
        r = player.eval_in_ctx(ctx, """(()=>{
          const eds=[...document.querySelectorAll('.edui-editor')];
          let n=0;
          eds.forEach((ed,i)=>{
            try{
              const f=ed.querySelector('iframe');
              if(f && f.contentDocument && f.contentDocument.body){
                f.contentDocument.body.innerHTML='测试答案'+(i+1);
                n++;
              }
            }catch(e){}
          });
          return n;
        })()""", 12)
        print("写入成功:", r)
        check = player.eval_in_ctx(ctx, """(()=>{
          const out=[];
          document.querySelectorAll('.edui-editor iframe').forEach(f=>{
            try{ out.push(f.contentDocument.body.innerHTML); }catch(e){ out.push('(x)') }
          });
          return JSON.stringify(out);
        })()""", 10)
        print("内容:", check)
finally:
    close_player()
