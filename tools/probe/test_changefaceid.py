"""changefaceid 403 排查：试不同 fid / 方法 / Referer。"""
from __future__ import annotations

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
uid = s.uid
oid = sys.argv[1] if len(sys.argv) > 1 else "3f2e616894df22b91b946c396d066c25"
print(f"uid={uid} objectId={oid}")
for k, v in s.s.cookies.get_dict().items():
    if k in ("fid", "_uid", "uf", "cpi"):
        print(f"  cookie {k}={v}")

URL = "https://passport2-api.chaoxing.com/api/changefaceid"

COMBOS = [
    ("GET fid=1390", "get", {"objectid": oid, "uid": uid, "fid": "1390"}, {}),
    ("GET fid=23297", "get", {"objectid": oid, "uid": uid, "fid": "23297"}, {}),
    ("GET 无fid", "get", {"objectid": oid, "uid": uid}, {}),
    ("POST fid=1390", "post", {"objectid": oid, "uid": uid, "fid": "1390"}, {}),
    ("GET fid=1390 +UA", "get", {"objectid": oid, "uid": uid, "fid": "1390"},
     {"User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 Chrome/104.0.5112.97 Mobile Safari/537.36"}),
    ("GET fid=1390 +Origin", "get", {"objectid": oid, "uid": uid, "fid": "1390"},
     {"Origin": "https://passport2.chaoxing.com", "Referer": "https://passport2.chaoxing.com/"}),
]

for name, method, params, headers in COMBOS:
    try:
        if method == "get":
            r = s.get(URL, params=params, referer="https://passport2.chaoxing.com/", headers=headers, allow_redirects=False)
        else:
            r = s.post(URL, data=params, referer="https://passport2.chaoxing.com/", headers=headers, allow_redirects=False)
        body = (r.text or "").strip()
        short = body[:120].replace("\n", " ")
        mark = "✅" if '"result":true' in body or '"status":true' in body else "  "
        print(f"{mark} {name:24s} -> {r.status_code}  {short}")
    except Exception as exc:  # noqa: BLE001
        print(f"   {name:24s} -> ERR {exc}")
