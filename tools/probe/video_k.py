"""用正确的 k=学校id 取 dtoken，再上报视频进度。"""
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
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
SCHOOL = "1390"

study_ref = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}&courseId={CID}"
             f"&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

st = s.get(
    f"https://mooc1.chaoxing.com/ananas/status/{OBJ}",
    params={"k": SCHOOL, "flag": "normal", "ro": "0", "_dc": int(time.time() * 1000)},
    referer=study_ref,
).json()
print("keys:", list(st)[:12])
print("dtoken:", st.get("dtoken"), "duration:", st.get("duration"), "status:", st.get("status"))

DTOKEN = st.get("dtoken") or ""
DUR = int(st.get("duration") or 671)

url = f"https://mooc1.chaoxing.com/multimedia/log/a/{UID}/{DTOKEN}"
base = {
    "clazzid": CLZ, "duration": DUR, "clipTime": f"0_{DUR}", "objectId": OBJ,
    "otherInfo": f"nodeId_{KID}", "courseid": CID, "userid": UID, "isdrag": "0",
    "view": "pc", "enc": ENC, "rt": "0.9", "dtype": "Video", "snapshot": "0",
}
for pt in (3, 20):
    p = {**base, "playingTime": str(pt), "_t": int(time.time() * 1000)}
    r = s.get(url, params=p, referer=study_ref)
    body = (r.text or "").strip()
    print(f"playingTime={pt}: {r.status_code} {body[:260]}")
    time.sleep(1.5)
