"""探测视频进度上报接口，验证参数与返回。"""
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

UID = s.uid
OBJ = "fad31d108eaf3857d4c47551dac127d7"
DTOKEN = "a01c32168b58b9919688ca39037cd721"
DUR = 671
CID, CLZ, KID, ENC, CPI = "244776863", "145334073", "881714752", "2d483923ddb278dba6329e20e5db06e2", "485338477"
ref = f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s"

url = f"https://mooc1.chaoxing.com/multimedia/log/a/{UID}/{DTOKEN}"
params = {
    "clazzid": CLZ,
    "playingTime": 1,
    "duration": DUR,
    "clipTime": f"0_{DUR}",
    "objectId": OBJ,
    "otherInfo": "nodeId_0",
    "courseid": CID,
    "userid": UID,
    "isdrag": "0",
    "view": "pc",
    "enc": ENC,
    "rt": "0.9",
    "dtype": "Video",
    "snapshot": "0",
    "_t": int(time.time() * 1000),
}
r = s.get(url, params=params, referer=ref)
print("status", r.status_code, "len", len(r.text or ""))
print("body:", (r.text or "")[:500])
try:
    (ROOT / "data" / "dump" / "video_log_resp.json").write_text(r.text or "", encoding="utf-8")
except Exception:  # noqa: BLE001
    pass
