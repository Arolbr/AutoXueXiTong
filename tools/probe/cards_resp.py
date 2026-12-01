"""看 knowledge/cards 返回的到底是什么页面。"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()

CID, CLZ, KID, ENC, CPI = "244776863", "145334073", "881714752", "2d483923ddb278dba6329e20e5db06e2", "485338477"
ref = f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s"

params = {
    "clazzid": CLZ, "courseid": CID, "knowledgeid": KID, "num": "0", "ut": "s",
    "cpi": CPI, "v": "20160407-1", "isRedirect": "false", "personId": CPI, "enc": ENC,
}
r = s.get("https://mooc1.chaoxing.com/knowledge/cards", params=params, referer=ref)
body = r.text or ""
(ROOT / "data" / "dump" / "cards_resp.html").write_text(body, encoding="utf-8", errors="ignore")

txt = re.sub(r"<script.*?</script>", " ", body, flags=re.S)
txt = re.sub(r"<style.*?</style>", " ", txt, flags=re.S)
txt = re.sub(r"<[^>]+>", " ", txt)
txt = re.sub(r"\s+", " ", txt).strip()
print("纯文本前 600:", txt[:600])
print("\n含 iframe:", body.count("<iframe"))
for m in list(re.finditer(r"<iframe[^>]*>", body))[:6]:
    print("  ", re.sub(r"\s+", " ", m.group(0))[:260])
print("\n含 data-url / objectid:", body.count("objectid"))
