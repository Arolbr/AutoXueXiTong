"""自动识别 9010 验证码并提交，解除风控。"""
from __future__ import annotations

import sys
import time
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.ocr import get_ocr  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649836:156224629")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[24]
cpi = course.cpi or course.person_id
ref = api.study_url(course, ch)


def try_jobs() -> tuple[int, str]:
    r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
              params={"clazzid": course.clazz_id, "courseid": course.course_id,
                      "knowledgeid": ch.knowledge_id, "ut": "s", "cpi": cpi, "mooc2": 1},
              referer=ref)
    body = r.text or ""
    return r.status_code, body


ocr = get_ocr()
for attempt in range(1, 6):
    code, body = try_jobs()
    print(f"\n[第 {attempt} 次] cards -> {code}")
    if code == 200 and "mArg" in body:
        print("  ✅ 已解除风控，能拿到 mArg")
        sys.exit(0)
    if code != 202:
        print(f"  其它状态，页面片段: {body[:150]}")
        time.sleep(2)
        continue

    # 抓验证码图片（同一 session）
    img_url = f"https://mooc1.chaoxing.com/processVerifyPng.ac?t={int(time.time()*1000)}"
    ir = s.get(img_url, referer=ref)
    print(f"  验证码图片: {ir.status_code} {len(ir.content)} bytes  {ir.headers.get('Content-Type')}")
    if ir.status_code != 200 or len(ir.content) < 200:
        print("  图片没拿到")
        break

    # 保存备查
    p = ROOT / "data" / f"captcha_{attempt}.png"
    p.write_bytes(ir.content)

    # OCR
    try:
        from PIL import Image

        im = Image.open(BytesIO(ir.content))
    except Exception as exc:  # noqa: BLE001
        print("  打开图片失败:", exc)
        im = None
    if im is None:
        continue

    result = ocr.recognize(__import__("base64").b64encode(ir.content).decode())
    joined = str(result or "").strip()
    print(f"  OCR: {joined!r}")
    # 取 4 位字母数字
    import re

    cand = re.sub(r"[^0-9a-zA-Z]", "", joined)
    if len(cand) < 4:
        cand = re.sub(r"[^0-9a-zA-Z]", "", "".join(texts))
    ucode = cand[:4]
    print(f"  猜测验证码: {ucode!r}")
    if len(ucode) != 4:
        print("  识别不足 4 位，跳过")
        time.sleep(2)
        continue

    # 提交
    vr = s.post("https://mooc1.chaoxing.com/html/processVerify.ac",
                data={"app": "0", "ucode": ucode}, referer=ref, allow_redirects=False)
    print(f"  提交 -> {vr.status_code}  {(vr.text or '')[:120]}")
    time.sleep(2)
