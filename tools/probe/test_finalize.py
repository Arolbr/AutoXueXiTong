"""用 mArg 的完整字段补发 duration 上报，把 isPassed 打成 true。

适用场景：playTime 已经 == attDuration，但 isPassed 还是 false。
"""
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
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

SALT = "d_yHJ!$pdA~5"
VREF = "https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2025-0725-1842"


def get_enc(clazz, uid, jobid, obj, pt, dur):
    return md5(f"[{clazz}][{uid}][{jobid}][{obj}][{pt * 1000}][{SALT}][{dur * 1000}][0_{dur}]".encode()).hexdigest()


cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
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

targets = sys.argv[1:] or ["2.4", "2.6"]


def load_jobs(ch):
    r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
              params={"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                      "ut": "s", "cpi": cpi, "v": "2025-0424-1038-3", "mooc2": 1},
              referer=api.study_url(course, ch))
    m = re.findall(r"mArg=\{(.*?)\};", (r.text or "").replace(" ", ""))
    if not m:
        return []
    return json.loads("{" + m[0] + "}").get("attachments") or []


def finalize(ch, a, tries: int = 6, gap: float = 3.0) -> bool:
    obj = a["objectId"]
    jobid = str(a["jobid"])
    dur = int(a.get("attDuration") or 0)
    if not dur:
        return False
    other = str(a.get("otherInfo", "")).split("&")[0]
    st = s.get(f"https://mooc1.chaoxing.com/ananas/status/{obj}",
               params={"k": api.school_id, "flag": "normal", "ro": "0"}, referer=VREF).json()
    dtoken = st.get("dtoken", "")
    if not dtoken:
        print("  拿不到 dtoken")
        return False
    url = f"https://mooc1.chaoxing.com/mooc-ans/multimedia/log/a/{cpi}/{dtoken}"

    for i in range(1, tries + 1):
        for pt, isdrag in ((dur, 0), (dur, 4)):
            p = {"clazzId": course.clazz_id, "playingTime": pt, "duration": dur,
                 "clipTime": f"0_{dur}", "objectId": obj, "otherInfo": other,
                 "courseId": course.course_id, "jobid": jobid, "userid": uid,
                 "isdrag": isdrag, "view": "pc",
                 "enc": get_enc(course.clazz_id, uid, jobid, obj, pt, dur), "rt": "0.9",
                 "videoFaceCaptureEnc": a.get("videoFaceCaptureEnc", ""), "dtype": "Video",
                 "_t": int(time.time() * 1000), "attDuration": dur,
                 "attDurationEnc": a.get("attDurationEnc", ""), "courseEngineInfo": "false"}
            r = s.get(url, params=p, referer=VREF)
            try:
                js = r.json()
            except ValueError:
                js = {}
            passed = js.get("isPassed")
            print(f"  第{i}次 isdrag={isdrag}: HTTP {r.status_code} isPassed={passed}")
            if passed:
                return True
        time.sleep(gap)
    return False


for ch in chapters:
    if ch.num not in targets:
        continue
    print(f"\n=== {ch.num} {ch.title} ===")
    atts = load_jobs(ch)
    if not atts:
        print("  没有任务点")
        continue
    for a in atts:
        if a.get("type") != "video":
            continue
        print(f"  isPassed={a.get('isPassed')} playTime={a.get('playTime')} dur={a.get('attDuration')}")
        if a.get("isPassed"):
            print("  已经通过，跳过")
            continue
        ok = finalize(ch, a)
        print(f"  结果: {'通过 ✅' if ok else '仍未通过 ❌'}")
