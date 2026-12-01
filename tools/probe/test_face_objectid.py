"""用已上传的真实 objectId 走 updateqrstatus，看能否标记采集完成。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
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


def pick(pat, default=""):
    m = re.search(pat, html)
    return m.group(1) if m else default


u = pick(r'id="uuid"[^>]*value="([^"]+)"') or pick(r'value="([^"]+)"[^>]*id="uuid"')
qenc = pick(r'id="qrcEnc"[^>]*value="([^"]+)"') or pick(r'value="([^"]+)"[^>]*id="qrcEnc"')
clazz = pick(r'id="fcclazzId"[^>]*value="([^"]+)"') or course.clazz_id
cid = pick(r'id="fccourseId"[^>]*value="([^"]+)"') or course.course_id
print(f"uuid={u[:18]}… qrcEnc={qenc[:14]}… clazz={clazz} course={cid}")

OID = sys.argv[1] if len(sys.argv) > 1 else "3f2e616894df22b91b946c396d066c25"
print("objectId:", OID)

URL = "https://mooc1-api.chaoxing.com/qr/updateqrstatus"

# 试多种参数组合
COMBOS = [
    ("标准+realOid", {"clazzId": clazz, "courseId": cid, "uuid": u, "qrcEnc": qenc,
                     "objectId": OID, "failCount": 0, "compareResult": 0}),
    ("带faceid", {"clazzId": clazz, "courseId": cid, "uuid": u, "qrcEnc": qenc,
                 "objectId": OID, "faceId": OID, "failCount": 0, "compareResult": 0}),
    ("带enc/objectid小写", {"clazzId": clazz, "courseId": cid, "uuid": u, "qrcEnc": qenc,
                          "objectid": OID, "failCount": 0, "compareResult": 0}),
    ("加cpi+ismooc2", {"clazzId": clazz, "courseId": cid, "uuid": u, "qrcEnc": qenc,
                      "objectId": OID, "failCount": 0, "compareResult": 0,
                      "cpi": course.cpi or "", "ismooc2": 0}),
]

for label, data in COMBOS:
    try:
        r = s.post(URL, data=data, referer=ref)
        body = (r.text or "").strip()
        ok = '"status":true' in body
        print(f"{'✅' if ok else '  '} {label:20s} -> {r.status_code}  {body[:120]}")
    except Exception as exc:  # noqa: BLE001
        print(f"   {label:20s} -> ERR {exc}")

# 复查状态
st = s.get("https://mooc1-api.chaoxing.com/qr/getqrstatus",
           params={"uuid": u, "enc": qenc, "clazzid": clazz, "courseid": cid, "cpi": course.cpi or ""},
           referer=ref)
print(f"\ngetqrstatus -> {st.status_code} {(st.text or '')[:200]}")
