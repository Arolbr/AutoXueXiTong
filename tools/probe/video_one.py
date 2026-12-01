"""单次视频上报：保存完整响应，判断 403 原因；并尝试 POST。"""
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

st = s.get(f"https://mooc1.chaoxing.com/ananas/status/{OBJ}", params={"k": "1", "flag": "normal"},
           referer="https://mooc1.chaoxing.com/").json()
DTOKEN, DUR = st["dtoken"], int(st.get("duration") or 671)

ref = (f"https://mooc1.chaoxing.com/ananas/modules/video/index.html?objectid={OBJ}"
       f"&courseid={CID}&clazzid={CLZ}&knowledgeid={KID}&num=0&ut=s&cpi={CPI}&enc={ENC}")
url = f"https://mooc1.chaoxing.com/multimedia/log/a/{UID}/{DTOKEN}"
params = {
    "clazzid": CLZ, "playingTime": 1, "duration": DUR, "clipTime": f"0_{DUR}",
    "objectId": OBJ, "otherInfo": f"nodeId_{KID}", "courseid": CID, "userid": UID,
    "isdrag": 0, "view": "pc", "enc": ENC, "rt": 0.9, "dtype": "Video", "snapshot": 0,
    "_t": int(time.time() * 1000),
}

r = s.get(url, params=params, referer=ref)
body = r.text or ""
(ROOT / "data" / "dump" / "log_403.html").write_text(body, encoding="utf-8", errors="ignore")
txt = re.sub(r"<(script|style).*?</\1>", " ", body, flags=re.S)
txt = re.sub(r"<[^>]+>", " ", txt)
txt = re.sub(r"\s+", " ", txt).strip()
print("GET", r.status_code, "|", txt[:400])
print("headers:", dict(list(r.headers.items())[:8]))

time.sleep(1.5)
r2 = s.post(url, params=params, data={}, referer=ref,
            headers={"X-Requested-With": "XMLHttpRequest", "Content-Type": "application/x-www-form-urlencoded"})
b2 = r2.text or ""
(ROOT / "data" / "dump" / "log_post.html").write_text(b2, encoding="utf-8", errors="ignore")
t2 = re.sub(r"<(script|style).*?</\1>", " ", b2, flags=re.S)
t2 = re.sub(r"<[^>]+>", " ", t2)
t2 = re.sub(r"\s+", " ", t2).strip()
print("POST", r2.status_code, "|", t2[:400])
