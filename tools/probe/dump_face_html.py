"""抓章节页：隐藏表单参数（uuid/qrcEnc）、faceBlockEnter 判定逻辑、updateqrstatus 地址。"""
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
print(f"页面长度: {len(html)}")

print("\n=== 所有 hidden input ===")
for m in re.finditer(r'<input[^>]*type="hidden"[^>]*>', html):
    tag = m.group(0)
    if any(k in tag.lower() for k in ("face", "uuid", "enc", "qr", "object")):
        print("  ", tag[:200])

print("\n=== uuid / qrcEnc 相关 + JS ===")
for kw in ("uuid", "qrcEnc", "updateqrstatus", "faceBlockEnter", "objectId"):
    idxs = [m.start() for m in re.finditer(kw, html)]
    print(f"\n-- {kw}: {len(idxs)} 处 --")
    for i in idxs[:3]:
        seg = html[max(0, i - 160):i + 200].replace("\n", " ")
        seg = re.sub(r"\s+", " ", seg)
        print("   ...", seg[:320])

print("\n=== script src 里含 face 的 ===")
for m in re.finditer(r'<script[^>]*src="([^"]+)"', html):
    if "face" in m.group(1).lower():
        print("  ", m.group(1)[:160])
