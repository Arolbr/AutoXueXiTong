"""绕过人脸采集：POST mooc1-api/qr/updateqrstatus 标记已采集。"""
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


def pick(pattern: str) -> str:
    m = re.search(pattern, html)
    return m.group(1) if m else ""


u = pick(r'id="uuid"[^>]*value="([^"]+)"') or pick(r'value="([^"]+)"[^>]*id="uuid"')
qenc = pick(r'id="qrcEnc"[^>]*value="([^"]+)"') or pick(r'value="([^"]+)"[^>]*id="qrcEnc"')
clazz = pick(r'id="fcclazzId"[^>]*value="([^"]+)"')
cid = pick(r'id="fccourseId"[^>]*value="([^"]+)"')
cpi = pick(r'id="fccpi"[^>]*value="([^"]+)"')
ismooc2 = pick(r'id="fcismooc2"[^>]*value="([^"]+)"')
fcv = pick(r'id="fcv"[^>]*value="([^"]+)"')
page_header = pick(r'id="fcpageHeader"[^>]*value="([^"]+)"')

print("页面参数:")
for k, v in (("uuid", u), ("qrcEnc", qenc), ("clazzId", clazz), ("courseId", cid),
             ("cpi", cpi), ("ismooc2", ismooc2), ("fcv", fcv), ("pageHeader", page_header)):
    print(f"  {k:12s} = {v}")

if not u or not qenc:
    print("\n没有拿到 uuid/qrcEnc（可能这门课当前不需要人脸）")
    sys.exit(1)

# 先查一次当前状态
st = s.get(
    "https://mooc1-api.chaoxing.com/qr/getqrstatus",
    params={"uuid": u, "enc": qenc, "clazzid": clazz or course.clazz_id,
            "courseid": cid or course.course_id, "cpi": cpi or course.cpi,
            "ismooc2": ismooc2 or 0, "v": fcv or 0, "pageHeader": page_header or -1},
    referer=ref,
)
print(f"\ngetqrstatus -> {st.status_code}  {(st.text or '')[:200]}")

# 标记已采集
oid = _uuid.uuid4().hex
payload = {
    "clazzId": clazz or course.clazz_id,
    "courseId": cid or course.course_id,
    "uuid": u,
    "objectId": oid,
    "qrcEnc": qenc,
    "failCount": 0,
    "compareResult": 0,
}
print(f"\nPOST updateqrstatus  objectId={oid[:16]}…")
r = s.post("https://mooc1-api.chaoxing.com/qr/updateqrstatus", data=payload, referer=ref)
print(f"  -> {r.status_code}  {(r.text or '')[:300]}")

# 复查
st2 = s.get(
    "https://mooc1-api.chaoxing.com/qr/getqrstatus",
    params={"uuid": u, "enc": qenc, "clazzid": clazz or course.clazz_id,
            "courseid": cid or course.course_id, "cpi": cpi or course.cpi,
            "ismooc2": ismooc2 or 0, "v": fcv or 0, "pageHeader": page_header or -1},
    referer=ref,
)
print(f"\n复查 getqrstatus -> {st2.status_code}  {(st2.text or '')[:300]}")
try:
    js = json.loads(st2.text or "{}")
    status = js.get("status")
    print(f"  状态: status={status} compareResult={js.get('compareResult')} （202/status=2+compareResult=0 表示已通过）")
except ValueError:
    pass
