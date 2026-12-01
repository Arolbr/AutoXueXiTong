"""作业列表正确姿势：stucoursemiddle -> stu 页 -> 解析 iframe 的 stuenc -> work/list。"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar import endpoints as ep  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

CID, CLZ, CPI = "244776863", "145334073", "485338477"

# 1) stucoursemiddle 会 302 到带 enc 的 stu 页
r = s.get(ep.COURSE_MIDDLE, params={
    "courseid": CID, "clazzid": CLZ, "cpi": CPI, "ismooc2": "1", "v": "2"},
    referer="https://i.chaoxing.com/")
print("1) final url:", r.url[:180])
enc = parse_qs(urlparse(r.url).query).get("enc", [""])[0]
print("   enc:", enc)

# 2) 打开作业区
r2 = s.get(ep.COURSE_DETAIL, params={
    "courseid": CID, "clazzid": CLZ, "cpi": CPI, "enc": enc,
    "pageHeader": "8", "v": "2", "hideHead": "0"},
    referer="https://mooc2-ans.chaoxing.com/")
html = r2.text or ""
print("2) stu len:", len(html))
(ROOT / "data" / "dump" / "stu_work.html").write_text(html, encoding="utf-8", errors="ignore")

m = re.search(r'<iframe[^>]*src="([^"]*work/list[^"]*)"', html)
if not m:
    m = re.search(r'src="([^"]*work[^"]*)"', html)
print("3) iframe src:", (m.group(1)[:220] if m else "未找到"))

if m:
    url = m.group(1)
    if url.startswith("//"):
        url = "https:" + url
    r3 = s.get(url, referer=r2.url)
    body = r3.text or ""
    print(f"4) work/list: {r3.status_code} {len(body)}B")
    (ROOT / "data" / "dump" / "work_list_final.html").write_text(body, encoding="utf-8", errors="ignore")
    txt = re.sub(r"<(script|style).*?</\1>", " ", body, flags=re.S)
    txt = re.sub(r"<[^>]+>", " ", txt)
    print("   text:", re.sub(r"\s+", " ", txt)[:400])
    print("   作业条目:", len(re.findall(r'workid|workId|"title"', body)))
