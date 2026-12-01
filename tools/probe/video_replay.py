"""按 CDP 抓到的真实参数复现视频上报，再做参数消减测试。"""
from __future__ import annotations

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
JOBID = "1572166572028801"
CID, CLZ, KID = "244776863", "145334073", "881714752"
CPI = "485338477"
ENC = "8d08e6704f09ec915445c03e98bd06cd"
OTHER_ENC = "a93416ce1b6d09ea58954b5b6c7e3a3e"
ATT_ENC = "0bde287d06d1e129a92a83ff4d8621e5"
DUR = 671
REF = "https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2026-1113-2201"

url = f"https://mooc1.chaoxing.com/mooc-ans/multimedia/log/a/{UID}/{DTOKEN}"

full = {
    "clazzId": CLZ, "duration": DUR, "clipTime": f"0_{DUR}", "objectId": OBJ,
    "otherInfo": f"nodeId_{KID}-cpi_{CPI}-rt_d-ds_d-ff_d-be_0_0-vt_1-v_6-enc_{OTHER_ENC}",
    "courseId": CID, "jobid": JOBID, "userid": UID, "isdrag": 0, "view": "pc",
    "enc": ENC, "rt": "0.9", "videoFaceCaptureEnc": "", "dtype": "Video",
    "attDuration": DUR, "attDurationEnc": ATT_ENC, "courseEngineInfo": "false",
}

trials = [
    ("full", {**full, "playingTime": 61}, True),
    ("no_att", {**full, "playingTime": 62, "attDurationEnc": "", "attDuration": ""}, True),
    ("short_other", {**full, "playingTime": 63,
                     "otherInfo": f"nodeId_{KID}-cpi_{CPI}"}, True),
    ("minimal", {"clazzId": CLZ, "playingTime": 64, "duration": DUR, "clipTime": f"0_{DUR}",
                 "objectId": OBJ, "otherInfo": f"nodeId_{KID}", "courseId": CID,
                 "userid": UID, "isdrag": 0, "view": "pc", "enc": ENC, "rt": "0.9",
                 "dtype": "Video"}, True),
]

for name, params, _ in trials:
    params = {**params, "_t": int(time.time() * 1000)}
    r = s.get(url, params=params, referer=REF, headers={"Content-Type": "application/json"})
    body = (r.text or "").strip()
    print(f"{name:12s} {r.status_code} {body[:230]}")
    time.sleep(1.5)
