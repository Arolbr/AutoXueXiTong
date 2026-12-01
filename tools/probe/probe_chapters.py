"""探测章节列表接口：逐个候选 URL 请求，统计 chapter_item / knowledgeid 命中数。"""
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

OUT = ROOT / "data" / "dump"
OUT.mkdir(parents=True, exist_ok=True)

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

CID, CLZ, CPI = "268485010", "158120871", "485338477"
ENC = "69d4afe3527852862bf58b480097945a"

cands = [
    ("sc_mooc2", "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/studentcourse",
     {"courseid": CID, "clazzid": CLZ, "cpi": CPI, "enc": ENC, "t": int(time.time() * 1000)}),
    ("sc_mooc2_noenc", "https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/studentcourse",
     {"courseid": CID, "clazzid": CLZ, "cpi": CPI}),
    ("datalist", "https://mooc2-ans.chaoxing.com/mooc2-ans/coursedata/stu-datalist",
     {"courseid": CID, "clazzid": CLZ, "cpi": CPI, "enc": ENC}),
    ("sc_mooc1", "https://mooc1.chaoxing.com/mycourse/studentcourse",
     {"courseId": CID, "clazzid": CLZ, "personId": "", "ut": "s", "t": int(time.time() * 1000)}),
    ("sc_mooc1_enc", "https://mooc1.chaoxing.com/mycourse/studentcourse",
     {"courseId": CID, "clazzid": CLZ, "enc": ENC, "ut": "s"}),
]

for name, url, params in cands:
    try:
        r = s.get(url, params=params, referer="https://mooc2-ans.chaoxing.com/")
        h = r.text or ""
        (OUT / f"ch_{name}.html").write_text(h, encoding="utf-8", errors="ignore")
        print(
            f"{name:14s} {r.status_code} {len(h):7d}B  "
            f"chapter_item={h.count('chapter_item')} knowledgeid={h.count('knowledgeid')} "
            f"href_know={len(re.findall(r'href=.{0,40}knowledgeid', h))}"
        )
    except Exception as exc:  # noqa: BLE001
        print(f"{name:14s} ERROR {exc}")
    time.sleep(1.2)
