"""用列表里的完整 URL（含 enc）打开 answerId=0 的作业，看能否创建答题记录。"""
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
from superstar.homework import course_entry_url, list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
cfg.video.profile_dir = ROOT / "data" / "chrome-profile-diag"
cfg.video.port = 9397
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c

JS_DUMP = """(()=>{
  const out=[];
  document.querySelectorAll('li[data]').forEach(li=>{
    const d=(li.getAttribute('data')||'').replace(/&amp;/g,'&');
    const m=d.match(/workId=(\\d+)/); const a=d.match(/answerId=(\\d+)/);
    if(m) out.push({workId:m[1], answerId:a?a[1]:'', url:d});
  });
  return JSON.stringify(out);
})()"""

try:
    p = get_player(cfg, api)
    p._navigate(course_entry_url(course))
    time.sleep(14)
    p._eval("""(()=>{const a=[...document.querySelectorAll('li,a')].filter(e=>/^作业$/.test((e.innerText||'').trim()));if(a[0])a[0].click();return 1})()""", 6)
    time.sleep(10)
    ctx = p.find_frame_ctx("work/list", timeout=20)
    print("list ctx:", ctx)
    if not ctx:
        sys.exit(1)
    raw = p.eval_in_ctx(ctx, JS_DUMP, 15)
    items = json.loads(raw) if raw else []
    zero = [it for it in items if it.get("answerId") in ("", "0")]
    print(f"条目 {len(items)} 个，answerId=0 的 {len(zero)} 个")
    if not zero:
        print("都有 answerId 了")
        sys.exit(0)

    target = zero[0]
    print(f"\n目标: workId={target['workId']} url={target['url'][:130]}")

    # 用这个完整 URL 在新 tab 打开
    p._navigate(target["url"])
    time.sleep(12)
    txt = p.page_text(300)
    print("打开后页面:", txt[:220])
    real = p.chapter_quiz_url() or ""
    print("frame URL:", real[:150])

    # 复查列表
    p._navigate(course_entry_url(course))
    time.sleep(12)
    p._eval("""(()=>{const a=[...document.querySelectorAll('li,a')].filter(e=>/^作业$/.test((e.innerText||'').trim()));if(a[0])a[0].click();return 1})()""", 6)
    time.sleep(10)
    ctx2 = p.find_frame_ctx("work/list", timeout=20)
    raw2 = p.eval_in_ctx(ctx2, JS_DUMP, 15) if ctx2 else ""
    items2 = json.loads(raw2) if raw2 else []
    for it in items2:
        if it["workId"] == target["workId"]:
            print(f"\n复查 workId={it['workId']}: answerId={it['answerId']} -> {'创建成功 ✅' if it['answerId'] not in ('','0') else '仍是 0 ❌'}")
finally:
    close_player()
