"""验证：requests 按 16x 节奏上报（不发视频流），能否拿到 isPassed=true。"""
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
RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 16.0
STEP = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0   # 上报间隔秒


def get_enc(clazz, uid, jobid, obj, pt, dur):
    return md5(f"[{clazz}][{uid}][{jobid}][{obj}][{pt * 1000}][{SALT}][{dur * 1000}][0_{dur}]".encode()).hexdigest()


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
uid, cpi = s.uid, course.cpi

target = None
for ch in chapters:
    if ch.finished or ch.job_count == 0:
        continue
    r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
              params={"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                      "ut": "s", "cpi": cpi, "v": "2025-0424-1038-3", "mooc2": 1},
              referer=api.study_url(course, ch))
    m = re.findall(r"mArg=\{(.*?)\};", (r.text or "").replace(" ", ""))
    if not m:
        continue
    atts = json.loads("{" + m[0] + "}").get("attachments") or []
    vid = next((a for a in atts if a.get("attDuration") and not a.get("isPassed")), None)
    if vid and int(vid.get("playTime") or 0) == 0:   # 挑一个完全没开始的
        target = (ch, vid)
        break

if not target:
    print("没有完全未开始的视频，改用任意未通过任务点")
    for ch in chapters:
        if ch.finished or ch.job_count == 0:
            continue
        r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
                  params={"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                          "ut": "s", "cpi": cpi, "v": "2025-0424-1038-3", "mooc2": 1},
                  referer=api.study_url(course, ch))
        m = re.findall(r"mArg=\{(.*?)\};", (r.text or "").replace(" ", ""))
        if not m:
            continue
        atts = json.loads("{" + m[0] + "}").get("attachments") or []
        vid = next((a for a in atts if a.get("attDuration") and not a.get("isPassed")), None)
        if vid:
            target = (ch, vid)
            break

if not target:
    print("没有可测任务点")
    sys.exit(1)

ch, vid = target
obj, jobid = vid["objectId"], str(vid["jobid"])
other = vid["otherInfo"].split("&")[0]
st = s.get(f"https://mooc1.chaoxing.com/ananas/status/{obj}",
           params={"k": api.school_id, "flag": "normal", "ro": "0"}, referer=VREF).json()
dur = int(st["duration"])
dtoken = st["dtoken"]
url = f"https://mooc1.chaoxing.com/mooc-ans/multimedia/log/a/{cpi}/{dtoken}"
start_pt = int(vid.get("playTime") or 0) // 1000

print(f"章节: {ch.title}")
print(f"duration={dur} 起始进度={start_pt} 倍速={RATE}x 间隔={STEP}s")
print(f"预计耗时: {(dur - start_pt) / RATE:.0f}s\n")


def report(pt: int, isdrag: int = 0) -> tuple[int, dict]:
    p = {"clazzId": course.clazz_id, "playingTime": pt, "duration": dur, "clipTime": f"0_{dur}",
         "objectId": obj, "otherInfo": other, "courseId": course.course_id, "jobid": jobid,
         "userid": uid, "isdrag": isdrag, "view": "pc",
         "enc": get_enc(course.clazz_id, uid, jobid, obj, pt, dur), "rt": "0.9",
         "videoFaceCaptureEnc": vid.get("videoFaceCaptureEnc", ""), "dtype": "Video",
         "_t": int(time.time() * 1000), "attDuration": dur,
         "attDurationEnc": vid.get("attDurationEnc", ""), "courseEngineInfo": "false"}
    r = s.get(url, params=p, referer=VREF)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {"raw": (r.text or "")[:120]}


t0 = time.time()
pt = start_pt
passed = False
i = 0
while pt < dur and not passed:
    i += 1
    pt = min(dur, pt + int(RATE * STEP))
    code, js = report(pt)
    if i % 5 == 0 or pt >= dur:
        print(f"  {i:2d}. pt={pt:4d}/{dur} HTTP {code} passed={js.get('isPassed')}  {time.time() - t0:.0f}s")
    if js.get("isPassed"):
        passed = True
        break
    time.sleep(STEP)

if not passed:
    print("\n到末尾没通过，补发 3 次")
    for k in range(3):
        time.sleep(1.0)
        code, js = report(dur, isdrag=4)
        print(f"  补发{k + 1}: HTTP {code} passed={js.get('isPassed')}")
        if js.get("isPassed"):
            passed = True
            break

print(f"\n结果: isPassed={passed}  总耗时 {time.time() - t0:.1f}s  上报 {i} 次")
