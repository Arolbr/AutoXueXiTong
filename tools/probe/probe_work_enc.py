"""用课程级 enc 试作业列表接口。"""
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
ENC_COURSE = "df526996d06a568681f21fbbb6ee2e52"
ENC_CHAP = "2d483923ddb278dba6329e20e5db06e2"

tests = [
    ("list_course_enc", "https://mooc1.chaoxing.com/mooc2/work/list",
     {"courseId": CID, "classId": CLZ, "cpi": CPI, "enc": ENC_COURSE}),
    ("list_course_enc_ut", "https://mooc1.chaoxing.com/mooc2/work/list",
     {"courseId": CID, "classId": CLZ, "cpi": CPI, "enc": ENC_COURSE, "ut": "s"}),
    ("list_chap_enc", "https://mooc1.chaoxing.com/mooc2/work/list",
     {"courseId": CID, "classId": CLZ, "cpi": CPI, "enc": ENC_CHAP}),
    ("list_noenc", "https://mooc1.chaoxing.com/mooc2/work/list",
     {"courseId": CID, "classId": CLZ, "cpi": CPI}),
]
for name, url, params in tests:
    try:
        r = s.get(url, params=params, referer=f"https://mooc2-ans.chaoxing.com/mooc2-ans/mycourse/stu?courseid={CID}&clazzid={CLZ}&cpi={CPI}&enc={ENC_COURSE}")
        body = r.text or ""
        title = re.search(r"<title>(.*?)</title>", body, re.S)
        txt = re.sub(r"<(script|style).*?</\1>", " ", body, flags=re.S)
        txt = re.sub(r"<[^>]+>", " ", txt)
        txt = re.sub(r"\s+", " ", txt).strip()
        print(f"\n{name}: {r.status_code} {len(body)}B  title={title.group(1).strip() if title else '-'}")
        print("   text:", txt[:260])
        if len(body) > 3000:
            (ROOT / "data" / "dump" / f"{name}.html").write_text(body, encoding="utf-8", errors="ignore")
            for kw in ("作业", "workId", "未交", "已交", "截止", "work-title"):
                print(f"   {kw}: {body.count(kw)}")
    except Exception as exc:  # noqa: BLE001
        print(f"{name}: ERROR {exc}")
