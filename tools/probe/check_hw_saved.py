"""重新打开作业，检查服务端是否保存了草稿答案。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import HomeworkItem, homework_url, list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
cfg.video.profile_dir = ROOT / "data" / "chrome-profile-diag"
cfg.video.port = 9399
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

wid = sys.argv[1] if len(sys.argv) > 1 else "56791045"

JS_ANS = """(()=>{
  const out={};
  document.querySelectorAll('input[id^=answer]').forEach(i=>{
    if(i.id.indexOf('answertype')===0) return;
    if(i.id==='answerId') return;
    out[i.id]=(i.value||'').slice(0,40);
  });
  // 选项选中状态
  const sel=[];
  document.querySelectorAll('.answerBg,.questionLi .answerBg').forEach(b=>{
    const c=(b.className||'').toString();
    if(/check_answer|cur|selected|active/.test(c)){
      const sp=b.querySelector('span[data]');
      sel.push(sp?sp.getAttribute('data'):'?');
    }
  });
  return JSON.stringify({inputs:out, selected:sel});
})()"""

try:
    p = get_player(cfg, api)
    items = list_homeworks(p, cfg, course)
    item = next((i for i in items if i.work_id == wid), None)
    if not item:
        print("没找到作业", wid)
        sys.exit(1)
    print(f"作业 {item.title} answerId={item.answer_id}")
    p._navigate(homework_url(course, item))
    time.sleep(12)
    print("页面:", p.page_text(120)[:120])
    raw = p._eval(JS_ANS, 15)
    print("\n答案状态:", raw)
finally:
    close_player()
