"""dump getstatus() 等 face 相关函数全文，找出「标记已采集」的接口。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265654978:155650185")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]
ref = api.study_url(course, ch)
html = s.get(ref, referer=ref).text or ""

# 抽所有 <script> 内联代码
scripts = re.findall(r"<script[^>]*>(.*?)</script>", html, re.S)
code = "\n".join(scripts)
print(f"内联 JS 长度: {len(code)}\n")

# 找函数定义
for fn in ("getstatus", "callstatus", "getQRCodeURLShow", "updateqrstatus", "checkFace"):
    for m in re.finditer(rf"function\s+{fn}\s*\(", code):
        start = m.start()
        # 粗略截取到下一个 function
        nxt = code.find("function ", start + 10)
        seg = code[start:nxt if nxt > 0 else start + 2500]
        print(f"===== {fn} =====")
        print(re.sub(r"\n\s*", "\n", seg)[:1800])
        print()

# 所有 ajax 的 url
print("===== 所有 ajax url =====")
for m in re.finditer(r"url\s*:\s*([^,\n]+)", code):
    print("  ", m.group(1).strip()[:160])
print()
print("===== 所有 _HOST_ 变量拼接 =====")
for m in re.finditer(r"_HOST_[A-Z0-9_]_\s*\+\s*[\"']([^\"']+)", code):
    print("  ", m.group(1)[:160])
