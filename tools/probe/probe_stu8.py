"""直接请求课程 stu 页的 pageHeader=8（作业区），看能否拿到作业列表。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

CID, CLZ, CPI = "244776863", "145334073", "485338477"
ENC = "df526996d06a568681f21fbbb6ee2e52"
base = "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu"
params = {
    "courseid": CID, "clazzid": CLZ, "cpi": CPI, "enc": ENC,
    "pageHeader": "8", "v": "2", "hideHead": "0",
}
r = s.get(base, params=params, referer="https://mooc2-ans.chaoxing.com/")
body = r.text or ""
print("status", r.status_code, "len", len(body))
(ROOT / "data" / "dump" / "stu_header8.html").write_text(body, encoding="utf-8", errors="ignore")

for kw in ("作业", "workId", "workid", "未交", "已交", "截止", "iframe", "work/list", "pageHeader"):
    print(f"  {kw}: {body.count(kw)}")

for m in list(re.finditer(r'<(?:iframe|a|li|div)[^>]*(?:work|作业)[^>]*>', body))[:10]:
    print("  TAG:", re.sub(r"\s+", " ", m.group(0))[:220])

print("\n=== 含 workId 的片段 ===")
i = body.find("workId")
if i > 0:
    print(re.sub(r"\s+", " ", body[max(0, i - 300): i + 500])[:900])
