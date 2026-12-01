"""试不同 UA / 请求头组合，看 updateqrstatus 哪种能过。"""
from __future__ import annotations

import json
import re
import sys
import uuid as _uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265654978:155650185")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]
ref = api.study_url(course, ch)
html = s.get(ref, referer=ref).text or ""


def pick(pat: str, default: str = "") -> str:
    m = re.search(pat, html)
    return m.group(1) if m else default


u = pick(r'id="uuid"[^>]*value="([^"]+)"') or pick(r'value="([^"]+)"[^>]*id="uuid"')
qenc = pick(r'id="qrcEnc"[^>]*value="([^"]+)"') or pick(r'value="([^"]+)"[^>]*id="qrcEnc"')
clazz = pick(r'id="fcclazzId"[^>]*value="([^"]+)"') or course.clazz_id
cid = pick(r'id="fccourseId"[^>]*value="([^"]+)"') or course.course_id
print(f"uuid={u[:20]}… qrcEnc={qenc[:16]}… clazz={clazz} course={cid}")

URL = "https://mooc1-api.chaoxing.com/qr/updateqrstatus"

UA_APP = "Mozilla/5.0 (Linux; Android 12; SM-G991B Build/SP1A.210812.016; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/104.0.5112.97 Mobile Safari/537.36"
UA_WEB = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

COMBOS = [
    ("原样(会话UA)", {}),
    ("APP-UA", {"User-Agent": UA_APP}),
    ("APP-UA+Origin", {"User-Agent": UA_APP, "Origin": "https://mooc1.chaoxing.com"}),
    ("APP-UA+Origin+XRW", {"User-Agent": UA_APP, "Origin": "https://mooc1.chaoxing.com",
                            "X-Requested-With": "XMLHttpRequest"}),
    ("APP-UA+Referer-app", {"User-Agent": UA_APP,
                             "Referer": "https://mooc1.chaoxing.com/mooc-ans/mycourse/studentstudy"}),
    ("web-UA+Origin", {"User-Agent": UA_WEB, "Origin": "https://mooc1.chaoxing.com",
                        "X-Requested-With": "XMLHttpRequest"}),
]

for name, headers in COMBOS:
    oid = _uuid.uuid4().hex
    data = {
        "clazzId": clazz,
        "courseId": cid,
        "uuid": u,
        "objectId": oid,
        "qrcEnc": qenc,
        "failCount": 0,
        "compareResult": 0,
    }
    try:
        h = dict(headers)
        h.setdefault("Referer", ref)
        r = s.post(URL, data=data, referer=h.pop("Referer", ref), headers=h)
        body = (r.text or "")[:140].replace("\n", " ")
        mark = "✅" if '"status":true' in body else "  "
        print(f"{mark} {name:24s} -> {r.status_code}  {body}")
    except Exception as exc:  # noqa: BLE001
        print(f"   {name:24s} -> ERR {exc}")
