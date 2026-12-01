"""决定性实验：正确 enc + 直接上报 playingTime=duration，看服务端是否认。"""
from __future__ import annotations

import json
import re
import sys
import time
from hashlib import md5
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

SALT = "d_yHJ!$pdA~5"


def get_enc(clazz_id: str, uid: str, jobid: str, object_id: str, playing_time: int, duration: int) -> str:
    s = (
        f"[{clazz_id}][{uid}][{jobid}][{object_id}]"
        f"[{playing_time * 1000}][{SALT}][{duration * 1000}][0_{duration}]"
    )
    return md5(s.encode()).hexdigest()


cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
uid = s.uid

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
ch = chapters[4]
print(f"章节: {ch.title} | uid={uid} | cpi={course.cpi}")

# 1) 用上游参数拿 mArg
r = s.get(
    "https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
    params={
        "clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
        "ut": "s", "cpi": course.cpi, "v": "2025-0424-1038-3", "mooc2": 1,
    },
    referer=api.study_url(course, ch),
)
body = r.text or ""
m = re.findall(r"mArg=\{(.*?)\};", body.replace(" ", ""))
if not m:
    print("没拿到 mArg")
    sys.exit(1)
data = json.loads("{" + m[0] + "}")
atts = data.get("attachments") or []
print(f"\n任务点 {len(atts)} 个:")
for a in atts:
    print(f"  type={a.get('type')} name={str(a.get('name'))[:30]} "
          f"jobid={a.get('jobid')} objectid={a.get('objectid')} "
          f"attDuration={a.get('attDuration')}")

video = next((a for a in atts if str(a.get("type")) in ("insertvideo", "video") or a.get("attDuration")), None)
if not video:
    print("这节没有视频任务点")
    sys.exit(0)

obj = str(video.get("objectId") or video.get("objectid") or "")
jobid = str(video.get("jobid"))
other = str(video.get("otherInfo", "")).split("&")[0]
att_dur_enc = str(video.get("attDurationEnc", ""))
print(f"\n视频: objectid={obj} jobid={jobid}")
print(f"otherInfo: {other[:120]}")

# 2) 拿 dtoken / duration
st_resp = s.get(
    f"https://mooc1.chaoxing.com/ananas/status/{obj}",
    params={"k": course.school_id or api.school_id, "flag": "normal", "ro": "0", "_dc": int(time.time() * 1000)},
    referer=api.study_url(course, ch),
)
print(f"\nstatus HTTP {st_resp.status_code} len={len(st_resp.text or '')}")
print("  body:", (st_resp.text or "")[:200].replace("\n", " "))
try:
    st = st_resp.json()
except ValueError:
    print("  school_id 可能是空的:", repr(course.school_id), repr(api.school_id))
    st = {}
dtoken = st.get("dtoken", "")
dur = int(float(st.get("duration") or 0))
print(f"dtoken={dtoken} duration={dur}")
if not dtoken or not dur:
    print("拿不到 dtoken/duration，退出")
    sys.exit(1)

# 3) 先打开一次视频播放页，建立"播放会话"再上报
vpage = (
    "https://mooc1.chaoxing.com/ananas/modules/video/index.html"
    f"?objectid={obj}&courseid={course.course_id}&clazzid={course.clazz_id}"
    f"&knowledgeid={ch.knowledge_id}&num=0&ut=s&cpi={course.cpi}&v=20160407-1&edit=false&enc={ch.enc}"
)
vp = s.get(vpage, referer=api.study_url(course, ch))
print(f"视频页: HTTP {vp.status_code} {len(vp.text or '')}B")

url = f"https://mooc1.chaoxing.com/mooc-ans/multimedia/log/a/{uid}/{dtoken}"


def report(pt: int, isdrag: int = 3) -> tuple[int, dict]:
    params = {
        "clazzId": course.clazz_id,
        "playingTime": pt,
        "duration": dur,
        "clipTime": f"0_{dur}",
        "objectId": obj,
        "otherInfo": other,
        "courseId": course.course_id,
        "jobid": jobid,
        "userid": uid,
        "isdrag": isdrag,
        "view": "pc",
        "enc": get_enc(course.clazz_id, uid, jobid, obj, pt, dur),
        "rt": "0.9",
        "videoFaceCaptureEnc": str(video.get("videoFaceCaptureEnc", "")),
        "dtype": "Video",
        "_t": int(time.time() * 1000),
        "attDuration": dur,
        "attDurationEnc": att_dur_enc,
        "courseEngineInfo": "false",
    }
    resp = s.get(
        url,
        params=params,
        referer="https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2025-0725-1842",
        headers={
            "sec-ch-ua": '"Chromium";v="118", "Google Chrome";v="118", "Not=A?Brand";v="99"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
        },
    )
    try:
        return resp.status_code, resp.json()
    except ValueError:
        return resp.status_code, {"raw": (resp.text or "")[:200]}


print("\n--- 实验 0：照抄上游（playingTime=duration, isdrag=4）---")
code0, js0 = report(dur, isdrag=4)
print(f"  HTTP {code0}  {json.dumps(js0, ensure_ascii=False)[:300]}")

print("\n--- 实验 1：直接上报 95% 进度 ---")
code, js = report(int(dur * 0.95))
print(f"  HTTP {code}  {json.dumps(js, ensure_ascii=False)[:300]}")

time.sleep(2)
print("\n--- 实验 2：直接上报 duration-1 ---")
code2, js2 = report(max(1, dur - 1))
print(f"  HTTP {code2}  {json.dumps(js2, ensure_ascii=False)[:300]}")

print("\n--- 实验 3：正常小步（对照）---")
code3, js3 = report(10)
print(f"  HTTP {code3}  {json.dumps(js3, ensure_ascii=False)[:300]}")

if code0 == 403:
    import re as _re

    body = str(js0.get("raw", ""))
    txt = _re.sub(r"<(script|style).*?</\1>", " ", body, flags=_re.S)
    txt = _re.sub(r"<[^>]+>", " ", txt)
    print("\n403 详情:", _re.sub(r"\s+", " ", txt)[:250])
