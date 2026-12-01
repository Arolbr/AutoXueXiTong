"""临时探测：保存课程列表 / 章节页 / 任务点接口的原始响应，用于校准解析器。"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar import endpoints as ep  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

OUT = ROOT / "data" / "dump"
OUT.mkdir(parents=True, exist_ok=True)

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
print("uid:", s.uid)

COURSE_ID = sys.argv[1] if len(sys.argv) > 1 else "268485010"
CLAZZ_ID = sys.argv[2] if len(sys.argv) > 2 else "158120871"

tests = [
    ("courses_mooc2", ep.COURSE_LIST, {"courseType": "1", "courseFolderId": "0", "baseEducation": "0", "superstarClass": "0", "pageIndex": "0"}),
    ("courses_legacy", ep.COURSE_LIST_LEGACY, {"courseType": "1", "pageIndex": "0"}),
    ("chapter_page", ep.COURSE_DETAIL, {"courseid": COURSE_ID, "clazzid": CLAZZ_ID, "sc": "1", "t": int(time.time() * 1000), "pageHeader": "0"}),
    ("chapter_student", ep.COURSE_STUDENT, {"courseId": COURSE_ID, "clazzid": CLAZZ_ID, "personId": "", "t": int(time.time() * 1000)}),
]

for name, url, params in tests:
    try:
        r = s.get(url, params=params, referer="https://i.chaoxing.com/")
        body = r.text or ""
        (OUT / f"{name}.html").write_text(body, encoding="utf-8", errors="ignore")
        print(f"{name}: {r.status_code} {len(body)}B url={r.url[:120]}")
    except Exception as exc:  # noqa: BLE001
        print(f"{name}: ERROR {exc}")
    time.sleep(1)

# 用正则从课程列表页里看看 title 所在的标签
import re

html = (OUT / "courses_mooc2.html").read_text(encoding="utf-8", errors="ignore")
cands = re.findall(r'<(?:span|a|div|p)[^>]*class="[^"]*(?:title|name|course)[^"]*"[^>]*>[^<]{1,60}<', html)
print("\n课程标题候选标签（前 10）:")
for c in cands[:10]:
    print("  ", c[:160])

print("\n章节页里 chapter/knowledge 相关（前 10）:")
html2 = (OUT / "chapter_page.html").read_text(encoding="utf-8", errors="ignore")
for m in re.findall(r'<(?:div|a|li)[^>]*(?:chapter|knowledge)[^>]*>', html2)[:10]:
    print("  ", m[:160])
