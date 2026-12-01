"""视频任务点上报：多候选接口 / 多 enc 组合。"""
from __future__ import annotations

import json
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
JOBID = "1572166572028801"
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC_CHAPTER = "2d483923ddb278dba6329e20e5db06e2"
ENC_COURSE = "69d4afe3527852862bf58b480097945a"
CPI = "485338477"

st = s.get(f"https://mooc1.chaoxing.com/ananas/status/{OBJ}", params={"k": "1", "flag": "normal"},
           referer="https://mooc1.chaoxing.com/").json()
DTOKEN, DUR = st["dtoken"], int(st.get("duration") or 671)
print("dtoken:", DTOKEN, "duration:", DUR)

study_ref = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}&courseId={CID}"
             f"&clazzid={CLZ}&enc={ENC_CHAPTER}&cpi={CPI}&ut=s")


def show(name, r):
    t = r.text or ""
    txt = t.strip().replace("\n", " ")
    print(f"{name:26s} {r.status_code} {txt[:180]}")


# ① ananas/job/video 直接标记
for enc in (ENC_CHAPTER, ENC_COURSE):
    p = {"jobid": JOBID, "knowledgeid": KID, "courseid": CID, "clazzid": CLZ,
         "jtoken": DTOKEN, "enc": enc, "ut": "s", "cpi": CPI, "personId": CPI}
    r = s.get("https://mooc1.chaoxing.com/ananas/job/video", params=p, referer=study_ref)
    show(f"job/video enc={enc[:6]}", r)
    time.sleep(1.2)

# ② multimedia/log 换 enc / referer
for enc, ref, tag in (
    (ENC_COURSE, study_ref, "course_enc_studyref"),
    (ENC_CHAPTER, study_ref, "chap_enc_studyref"),
    ("", study_ref, "no_enc"),
):
    p = {"clazzid": CLZ, "playingTime": 5, "duration": DUR, "clipTime": f"0_{DUR}",
         "objectId": OBJ, "otherInfo": f"nodeId_{KID}", "courseid": CID, "userid": UID,
         "isdrag": 0, "view": "pc", "enc": enc, "rt": 0.9, "dtype": "Video", "snapshot": 0,
         "_t": int(time.time() * 1000)}
    r = s.get(f"https://mooc1.chaoxing.com/multimedia/log/a/{UID}/{DTOKEN}", params=p, referer=ref)
    show(f"log {tag}", r)
    time.sleep(1.2)

# ③ 重新取 status 后立刻上报（排除 token 过期）
st2 = s.get(f"https://mooc1.chaoxing.com/ananas/status/{OBJ}", params={"k": "1", "flag": "normal"},
            referer=study_ref).json()
p = {"clazzid": CLZ, "playingTime": 5, "duration": int(st2["duration"]),
     "clipTime": f"0_{int(st2['duration'])}", "objectId": OBJ, "otherInfo": f"nodeId_{KID}",
     "courseid": CID, "userid": UID, "isdrag": 0, "view": "pc", "enc": ENC_CHAPTER,
     "rt": 0.9, "dtype": "Video", "snapshot": 0, "_t": int(time.time() * 1000)}
r = s.get(f"https://mooc1.chaoxing.com/multimedia/log/a/{UID}/{st2['dtoken']}", params=p, referer=study_ref)
show("log fresh_token", r)
