"""视频上报参数矩阵测试：找 403 的触发点。"""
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
CID, CLZ, KID, ENC, CPI = "244776863", "145334073", "881714752", "2d483923ddb278dba6329e20e5db06e2", "485338477"

# 重新取 dtoken（每次上报前都取一次更稳）
st = s.get(
    f"https://mooc1.chaoxing.com/ananas/status/{OBJ}",
    params={"k": "1", "flag": "normal"},
    referer="https://mooc1.chaoxing.com/",
).json()
DTOKEN = st["dtoken"]
DUR = int(st.get("duration") or 671)
print("dtoken", DTOKEN, "duration", DUR)

video_ref = (
    f"https://mooc1.chaoxing.com/ananas/modules/video/index.html?objectid={OBJ}"
    f"&courseid={CID}&clazzid={CLZ}&knowledgeid={KID}&num=0&ut=s&cpi={CPI}&enc={ENC}"
)
url = f"https://mooc1.chaoxing.com/multimedia/log/a/{UID}/{DTOKEN}"

base = {
    "clazzid": CLZ,
    "duration": DUR,
    "clipTime": f"0_{DUR}",
    "objectId": OBJ,
    "courseid": CID,
    "userid": UID,
    "isdrag": "0",
    "view": "pc",
    "enc": ENC,
    "rt": "0.9",
    "dtype": "Video",
    "snapshot": "0",
}

trials = [
    ("nodeId_kid", {"playingTime": "1", "otherInfo": f"nodeId_{KID}"}, video_ref),
    ("nodeId_kid_ajax", {"playingTime": "1", "otherInfo": f"nodeId_{KID}"}, video_ref, {"X-Requested-With": "XMLHttpRequest"}),
    ("empty_other", {"playingTime": "1", "otherInfo": ""}, video_ref),
    ("nodeId_0", {"playingTime": "1", "otherInfo": "nodeId_0"}, video_ref),
]

for t in trials:
    name, extra, ref = t[0], t[1], t[2]
    hdr = t[3] if len(t) > 3 else {}
    params = {**base, **extra, "_t": int(time.time() * 1000)}
    try:
        r = s.get(url, params=params, referer=ref, headers=hdr)
        body = (r.text or "").strip()
        print(f"{name:16s} {r.status_code} {body[:200]}")
    except Exception as exc:  # noqa: BLE001
        print(f"{name:16s} ERROR {exc}")
    time.sleep(1.5)
