"""changefaceid 的 WAF 绕过尝试：补齐常见 header。"""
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

UA_MOBILE = ("Mozilla/5.0 (Linux; Android 13; RMX3800 Build/TP1A.220905.001; wv) "
             "AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/115.0.0.0 Mobile Safari/537.36")

URLS = [
    "https://passport2-api.chaoxing.com/api/changefaceid",
    "https://passport2.chaoxing.com/api/changefaceid",
    "https://passport2-api.chaoxing.com/v1/api/changefaceid",
]

BASE_H = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
    "User-Agent": UA_MOBILE,
    "Origin": "https://passport2.chaoxing.com",
    "Referer": "https://passport2.chaoxing.com/",
}

for url in URLS:
    for label, h in (
        ("minimal", {"User-Agent": UA_MOBILE}),
        ("full", BASE_H),
        ("full+noref", {k: v for k, v in BASE_H.items() if k != "Origin"}),
    ):
        try:
            r = s.get(url, params={"objectid": oid, "uid": uid, "fid": "1390"},
                      headers=h, referer=h.get("Referer", "https://passport2.chaoxing.com/"),
                      allow_redirects=False)
            body = (r.text or "").strip().replace("\n", " ")
            ok = '"result":true' in body or '"status":true' in body
            print(f"{'✅' if ok else '  '} {url.split('//')[1][:34]:36s} {label:10s} -> {r.status_code}  {body[:90]}")
        except Exception as exc:  # noqa: BLE001
            print(f"   {url.split('//')[1][:34]:36s} {label:10s} -> ERR {exc}")
