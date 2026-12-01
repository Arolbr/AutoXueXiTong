"""诊断：study 页为什么加载不出 video。"""
from __future__ import annotations

import re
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

chs = api.list_chapters(course)
ch = chs[13]      # 第 14 章「本量利分析的应用Ⅰ」
print(f"章节 {ch.num} {ch.title} kid={ch.knowledge_id}")
url = api.study_url(course, ch)
print("study_url:", url[:170])

# 1) requests 直接看 study 页
r = s.get(url, referer="https://mooc1.chaoxing.com/mycourse/studentcourse")
body = r.text or ""
txt = re.sub(r"<script.*?</script>", " ", body, flags=re.S)
txt = re.sub(r"<style.*?</style>", " ", txt, flags=re.S)
txt = re.sub(r"<[^>]+>", " ", txt)
txt = re.sub(r"\s+", " ", txt).strip()
print(f"\n[requests] {r.status_code} len={len(body)}")
print("  文本:", txt[:200] or "(空)")
for kw in ("操作异常", "验证码", "人脸", "登录", "无权限", "iframe", "mArg"):
    if kw in body:
        print(f"  含[{kw}]")

# 2) 浏览器打开看真实情况
try:
    p = get_player(cfg, api)
    p._navigate(url)
    time.sleep(16)
    txt2 = p.page_text(400)
    print(f"\n[浏览器] 文本: {txt2[:300]}")
    info = p._eval("""(()=>{
      let n=0, frames=[];
      function walk(doc,d){ if(d>5) return;
        try{
          doc.querySelectorAll('video').forEach(v=>{n++;});
          doc.querySelectorAll('iframe').forEach(f=>{ frames.push((f.src||'').slice(0,110)); walk2(f); });
        }catch(e){}
      }
      function walk2(f){ try{ if(f.contentDocument) walk(f.contentDocument,1); }catch(e){} }
      walk(document,0);
      return JSON.stringify({videos:n, iframes:frames.slice(0,6), url:location.href.slice(0,140)});
    })()""", 15)
    print("  DOM:", str(info)[:600])
finally:
    close_player()
