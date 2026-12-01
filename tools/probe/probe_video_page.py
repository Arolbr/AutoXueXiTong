"""取视频播放页，找上报逻辑与必要参数。"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

UID = s.uid
OBJ = "fad31d108eaf3857d4c47551dac127d7"
CID, CLZ, KID, ENC, CPI = "244776863", "145334073", "881714752", "2d483923ddb278dba6329e20e5db06e2", "485338477"

video_page = "https://mooc1.chaoxing.com/ananas/modules/video/index.html"
p = {
    "objectid": OBJ,
    "courseid": CID,
    "clazzid": CLZ,
    "knowledgeid": KID,
    "num": "0",
    "ut": "s",
    "cpi": CPI,
    "v": "20160407-1",
    "edit": "false",
    "enc": ENC,
    "jobid": "1572166572028801",
}
r = s.get(video_page, params=p, referer="https://mooc1.chaoxing.com/")
body = r.text or ""
print("video page:", r.status_code, len(body), r.url[:160])
(ROOT / "data" / "dump" / "video_page.html").write_text(body, encoding="utf-8", errors="ignore")

for kw in ("multimedia/log", "dtoken", "otherInfo", "objectid", "reportTime", "videojs"):
    print(f"  {kw:16s} {body.count(kw)}")

m = re.search(r"multimedia/log[^\"'<> ]{0,120}", body)
print("log url fragment:", m.group(0) if m else "none")

print("\nscript src:")
for m in re.finditer(r'<script[^>]*src="([^"]+)"', body):
    print("  ", m.group(1)[:160])

i = body.find("multimedia/log")
if i > 0:
    print("\ncontext:", re.sub(r"\s+", " ", body[max(0, i - 600): i + 600])[:1200])
