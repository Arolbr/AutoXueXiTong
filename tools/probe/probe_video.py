"""探测视频状态接口 ananas/status，拿 dtoken / duration。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

OBJ = "fad31d108eaf3857d4c47551dac127d7"
CID, CLZ, KID, ENC, CPI = "244776863", "145334073", "881714752", "2d483923ddb278dba6329e20e5db06e2", "485338477"
ref = f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s"

cands = [
    ("status_k", f"https://mooc1.chaoxing.com/ananas/status/{OBJ}", {"k": "1", "flag": "normal"}),
    ("status_plain", f"https://mooc1.chaoxing.com/ananas/status/{OBJ}", {"flag": "normal"}),
    ("status_dc", f"https://mooc1.chaoxing.com/ananas/status/{OBJ}", {"k": "0", "flag": "html5", "_dc": "1"}),
]

for name, url, p in cands:
    try:
        r = s.get(url, params=p, referer=ref)
        body = (r.text or "").strip()
        ok = body.startswith("{")
        print(f"{name:14s} {r.status_code} {len(body):6d}B json={ok} {body[:220]}")
        if ok:
            js = json.loads(body)
            (ROOT / "data" / "dump" / "video_status.json").write_text(
                json.dumps(js, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print("    keys:", list(js)[:20])
            print("    dtoken:", str(js.get("dtoken"))[:40], "duration:", js.get("duration"))
            break
    except Exception as exc:  # noqa: BLE001
        print(f"{name:14s} ERROR {exc}")
