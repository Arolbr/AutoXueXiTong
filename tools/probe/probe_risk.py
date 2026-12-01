"""查学习记录：总时长 / 进度 / 有没有异常标记。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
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

course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
print("课程:", course.title, "cpi:", course.cpi)

urls = [
    ("overall_score", "https://stat2-ans.chaoxing.com/stat2/overall-score/stu-score",
     {"courseid": course.course_id, "cpi": course.cpi, "clazzid": course.clazz_id, "ut": "s"}),
    ("learn_stat", "https://stat2-ans.chaoxing.com/stat2/overall-score/stu-course-count",
     {"courseid": course.course_id, "cpi": course.cpi, "clazzid": course.clazz_id}),
]
for name, url, params in urls:
    try:
        r = s.get(url, params=params, referer="https://mooc1.chaoxing.com/")
        body = r.text or ""
        print(f"\n[{name}] {r.status_code} {len(body)}B")
        txt = re.sub(r"<(script|style).*?</\1>", " ", body, flags=re.S)
        txt = re.sub(r"<[^>]+>", " ", txt)
        txt = re.sub(r"\s+", " ", txt).strip()
        print("  ", txt[:300] if txt else body[:300])
        # 异常关键词
        for kw in ("异常", "作弊", "违规", "代刷", "封禁", "风险"):
            if kw in body:
                print(f"  ⚠ 命中关键词: {kw}")
    except Exception as exc:  # noqa: BLE001
        print(f"[{name}] ERROR {exc}")

# 章节学习时长（study-data 接口）
try:
    r = s.get(
        "https://stat2-ans.chaoxing.com/stat2/study-data/index",
        params={"courseid": course.course_id, "clazzid": course.clazz_id, "cpi": course.cpi},
        referer="https://mooc1.chaoxing.com/",
    )
    body = r.text or ""
    print(f"\n[study-data] {r.status_code} {len(body)}B")
    for kw in ("异常", "作弊", "违规", "总时长", "学习时长"):
        if kw in body:
            i = body.find(kw)
            print(f"  {kw}: ...{re.sub(r'<[^>]+>', ' ', body[max(0,i-80):i+120])[:160]}...")
except Exception as exc:  # noqa: BLE001
    print("study-data ERROR", exc)
