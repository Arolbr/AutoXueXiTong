"""探测任务点数据接口（knowledge/cards 系列）。"""
from __future__ import annotations

import json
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

CID, CLZ, KID, ENC, CPI = "244776863", "145334073", "881714752", "2d483923ddb278dba6329e20e5db06e2", "485338477"

study_ref = (
    f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}&courseId={CID}"
    f"&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s"
)

params = {
    "clazzid": CLZ,
    "courseid": CID,
    "knowledgeid": KID,
    "num": "0",
    "ut": "s",
    "cpi": CPI,
    "v": "20160407-1",
    "isRedirect": "false",
    "personId": CPI,
    "enc": ENC,
}

cands = [
    ("mooc1_cards", "https://mooc1.chaoxing.com/knowledge/cards", params, study_ref),
    ("mooc1_ans_cards", "https://mooc1.chaoxing.com/mooc-ans/knowledge/cards", params, study_ref),
    ("mooc2_cards", "https://mooc2-ans.chaoxing.com/mooc2-ans/knowledge/cards", params, study_ref),
    ("mooc1_cards_noref", "https://mooc1.chaoxing.com/knowledge/cards", params, "https://i.chaoxing.com/"),
]

# 先访问 study 页建立 referer 上下文
try:
    r0 = s.get(study_ref, referer="https://mooc2-ans.chaoxing.com/")
    print(f"study page: {r0.status_code} {len(r0.text or '')}B  final={r0.url[:120]}")
    (ROOT / "data" / "dump" / "study_page.html").write_text(r0.text or "", encoding="utf-8", errors="ignore")
except Exception as exc:  # noqa: BLE001
    print("study page error:", exc)
time.sleep(1)

for name, url, p, ref in cands:
    try:
        r = s.get(url, params=p, referer=ref)
        body = r.text or ""
        head = body[:160].replace("\n", " ")
        is_json = body.lstrip().startswith("{")
        print(f"{name:20s} {r.status_code} {len(body):7d}B json={is_json}  {head}")
        if is_json:
            (ROOT / "data" / "dump" / f"{name}.json").write_text(body, encoding="utf-8", errors="ignore")
            js = json.loads(body)
            atts = js.get("attachments")
            if isinstance(atts, str):
                atts = json.loads(atts)
            print(f"    attachments={len(atts or [])} cards={len(js.get('cards') or [])}")
    except Exception as exc:  # noqa: BLE001
        print(f"{name:20s} ERROR {exc}")
    time.sleep(1.2)
