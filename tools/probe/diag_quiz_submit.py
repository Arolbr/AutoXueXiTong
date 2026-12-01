"""诊断章节测验提交：点提交后到底发生了什么。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer, Question  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.quiz import _OPT_SPLIT, answer_questions, detect_type, ocr_questions  # noqa: E402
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

try:
    player = get_player(cfg, api)
    player._navigate(api.study_url(course, ch))
    time.sleep(18)
    ctx = player.find_frame_ctx("doHomeWorkNew", timeout=25)
    print("ctx:", ctx)
    if not ctx:
        sys.exit(1)

    # 提交前状态
    before = player.eval_in_ctx(ctx, """(()=>{
      const btns=[...document.querySelectorAll('a,button,input[type=button]')]
        .map(b=>({t:(b.innerText||b.value||'').trim().slice(0,10),c:(b.className||'').toString().slice(0,40),oc:(b.getAttribute('onclick')||'').slice(0,60)}))
        .filter(x=>x.t);
      return JSON.stringify({btns:btns.slice(0,12), body:(document.body.innerText||'').replace(/\\s+/g,' ').slice(0,200)});
    })()""", 12)
    print("提交前:", before[:700])

    # 点提交
    r = player.eval_in_ctx(ctx, """(()=>{
      const hit=[...document.querySelectorAll('a,button,input[type=button]')]
        .find(b=>/^(提交)$/.test((b.innerText||b.value||'').trim()));
      if(!hit) return 'no-btn';
      hit.click();
      return 'clicked';
    })()""", 12)
    print("点提交:", r)
    time.sleep(3)

    after = player.eval_in_ctx(ctx, """(()=>{
      const pops=[...document.querySelectorAll('[class*=pop],[class*=layer],[class*=dialog],[class*=mask],[class*=tip]')]
        .filter(e=>{const t=(e.innerText||'').trim(); return t && t.length<200;})
        .map(e=>({c:(e.className||'').toString().slice(0,40), t:(e.innerText||'').replace(/\\s+/g,' ').slice(0,140)}))
        .slice(0,8);
      const ans={};
      document.querySelectorAll('input[id^=answer]').forEach(i=>{ if(!i.id.startsWith('answertype')) ans[i.id]=i.value.slice(0,60); });
      return JSON.stringify({pops:pops, ans:ans, body:(document.body.innerText||'').replace(/\\s+/g,' ').slice(0,260)});
    })()""", 12)
    print("\n提交后(frame):", after[:900])

    top = player.page_text(260)
    print("\n父窗口文本:", top[:260])

    # 再等一会看是否刷新
    time.sleep(5)
    after2 = player.eval_in_ctx(ctx, "(document.body.innerText||'').replace(/\\s+/g,' ').slice(0,260)", 12)
    print("\n再等 5 秒:", str(after2)[:260])
finally:
    close_player()
