"""关键实验：纯 requests 快速连续上报，看能否让 isPassed 变 true（= 秒刷）。"""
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
VREF = "https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2025-0725-1842"


def get_enc(clazz, uid, jobid, obj, pt, dur):
    return md5(
        f"[{clazz}][{uid}][{jobid}][{obj}][{pt * 1000}][{SALT}][{dur * 1000}][0_{dur}]".encode()
    ).hexdigest()


cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
uid = s.uid
cpi = course.cpi

# 找第一个还有视频任务点、且未完成的章节
target = None
for ch in chapters:
    if ch.finished or ch.job_count == 0:
        continue
    r = s.get(
        "https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
        params={"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                "ut": "s", "cpi": cpi, "v": "2025-0424-1038-3", "mooc2": 1},
        referer=api.study_url(course, ch),
    )
    m = re.findall(r"mArg=\{(.*?)\};", (r.text or "").replace(" ", ""))
    if not m:
        continue
    atts = json.loads("{" + m[0] + "}").get("attachments") or []
    vid = next((a for a in atts if a.get("attDuration") and not a.get("isPassed")), None)
    if vid:
        target = (ch, vid)
        break

if not target:
    print("没有可测的视频任务点")
    sys.exit(1)

ch, vid = target
obj, jobid = vid["objectId"], str(vid["jobid"])
other = vid["otherInfo"].split("&")[0]
st = s.get(f"https://mooc1.chaoxing.com/ananas/status/{obj}",
           params={"k": api.school_id, "flag": "normal", "ro": "0"}, referer=VREF).json()
dur = int(st["duration"])
dtoken = st["dtoken"]
url = f"https://mooc1.chaoxing.com/mooc-ans/multimedia/log/a/{cpi}/{dtoken}"
print(f"章节: {ch.title} | duration={dur} | 已播={vid.get('playTime')} | isPassed={vid.get('isPassed')}")
print(f"URL: {url[:100]}\n")


def report(pt: int, isdrag: int = 0) -> tuple[int, dict]:
    p = {
        "clazzId": course.clazz_id, "playingTime": pt, "duration": dur, "clipTime": f"0_{dur}",
        "objectId": obj, "otherInfo": other, "courseId": course.course_id, "jobid": jobid,
        "userid": uid, "isdrag": isdrag, "view": "pc",
        "enc": get_enc(course.clazz_id, uid, jobid, obj, pt, dur), "rt": "0.9",
        "videoFaceCaptureEnc": vid.get("videoFaceCaptureEnc", ""), "dtype": "Video",
        "_t": int(time.time() * 1000), "attDuration": dur,
        "attDurationEnc": vid.get("attDurationEnc", ""), "courseEngineInfo": "false",
    }
    r = s.get(url, params=p, referer=VREF)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {"raw": (r.text or "")[:150]}


print("=== 快速连发（每次 +60 秒，间隔 1.2 秒）===")
pt = 0
passed = False
for i in range(1, 13):
    pt = min(dur, pt + 60) if i > 1 else 60
    code, js = report(pt)
    print(f"  {i:2d}. pt={pt:4d} HTTP {code} {json.dumps(js, ensure_ascii=False)[:110]}")
    if js.get("isPassed"):
        passed = True
        print(f"\n>>> 第 {i} 次就通过了！总耗时约 {i * 1.2:.1f} 秒")
        break
    if pt >= dur:
        print("  已到 duration，继续重发几次看是否补判")
        for k in range(3):
            time.sleep(1.2)
            c2, j2 = report(dur, isdrag=4)
            print(f"    重发 {k + 1}: HTTP {c2} {json.dumps(j2, ensure_ascii=False)[:110]}")
            if j2.get("isPassed"):
                passed = True
                break
        break
    time.sleep(1.2)

print(f"\n结论: isPassed={passed}")
