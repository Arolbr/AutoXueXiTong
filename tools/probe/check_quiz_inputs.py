"""填空/简答写入后，检查 input#answer{qid} 是否真的被赋值，以及提交后的提示。"""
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

course = parse_course_spec("265655217:156224686")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]

JS_INPUTS = """(()=>{
  const o={};
  document.querySelectorAll('input[id^=answer]').forEach(i=>{
    if(i.id.indexOf('answertype')===0) return;
    o[i.id]=(i.value||'').slice(0,50);
  });
  return JSON.stringify(o);
})()"""

JS_BODY = "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,320)"

try:
    p = get_player(cfg, api)
    p._navigate(api.study_url(course, ch))
    time.sleep(18)
    ctx = p.find_frame_ctx("doHomeWorkNew", timeout=25)
    print("ctx:", ctx)
    if not ctx:
        sys.exit(1)

    print("写入前 inputs:", p.eval_in_ctx(ctx, JS_INPUTS, 12))
    n = p.open_text_editors(["405836415", "405836416"], ctx=ctx)
    print("点开作答框:", n)
    time.sleep(2)
    print("点开后 inputs:", p.eval_in_ctx(ctx, JS_INPUTS, 12))
    r = p.fill_text_answers(
        [
            {"qid": "405836415", "values": ["WAMP是Windows Apache MySQL PHP 的集成环境"]},
            {"qid": "405836416", "values": ["在httpd.conf中启用虚拟主机配置文件并配置VirtualHost"]},
        ],
        ctx=ctx,
    )
    print("fill 结果:", r)
    time.sleep(1)
    print("写入后 inputs:", p.eval_in_ctx(ctx, JS_INPUTS, 12))

    sub = p.submit_page(confirm=False, ctx=ctx)
    print("submit:", sub)
    time.sleep(3)
    print("提交后页面:", p.eval_in_ctx(ctx, JS_BODY, 12))
finally:
    close_player()
