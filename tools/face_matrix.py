"""人脸核验参数矩阵试验：找出哪种组合能让平台返回 status=true。

用法（项目根目录）：
    R:\\python\\python.exe -X utf8 tools\\face_matrix.py 18387786575 265654978 155650185 592782237 1202673744
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import requests

MYSQL = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
PC_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
# 学习通 App 的 UA（很多"请使用 App"判断只看它）
APP_UA = ("Dalvik/2.1.0 (Linux; U; Android 13; MI 13 Build/TKQ1.221114.001) "
          "(schild=5f9c2c1e) (deviceBrand=Xiaomi) (deviceModel=MI 13)")

TOKEN = "https://pan-yz.chaoxing.com/api/token/uservalid"
UPLOAD = "https://pan-yz.chaoxing.com/upload"
NEW = "https://mooc1-api.chaoxing.com/mooc-ans/facephoto/clientfacecheckstatus"
OLD = "https://mooc1-api.chaoxing.com/mooc-ans/knowledge/uploadInfo"
EXAM = "https://mooc1-api.chaoxing.com/exam-ans/exam/phone/face-compare"


def cookies_of(account: str) -> dict:
    env = dict(os.environ)
    env["MYSQL_PWD"] = env.get("MYSQL_PWD", "LBT2005428")
    out = subprocess.run(
        [MYSQL, "-u", "root", "-N", "--raw", "--default-character-set=utf8mb4", "-e",
         f"SELECT cx_cookies FROM superstar.app_user WHERE cx_username='{account}';"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return json.loads((out.stdout or "").strip())


def main() -> int:
    if len(sys.argv) < 6:
        print(__doc__)
        return 2
    account = sys.argv[1]
    course, clazz, cpi, chapter = sys.argv[2:6]

    cookies = cookies_of(account)
    puid = cookies.get("_uid") or cookies.get("UID") or ""

    def new_session(ua: str) -> requests.Session:
        s = requests.Session()
        s.trust_env = False
        s.cookies.update({k: v for k, v in cookies.items() if isinstance(v, str)})
        s.headers.update({"User-Agent": ua, "Referer": "https://mooc1.chaoxing.com/"})
        return s

    s = new_session(PC_UA)
    tok = json.loads(s.get(TOKEN, timeout=12).text or "{}").get("_token", "")

    img = Path(r"R:\SuperStarWebService\data\face") / f"{account}.jpg"
    if not img.exists():
        print("找不到照片:", img)
        return 1
    up = s.post(UPLOAD, params={"uploadtype": "face", "_token": tok, "puid": puid},
                files={"file": ("face.jpg", img.read_bytes(), "image/jpeg")}, timeout=30)
    js = json.loads(up.text or "{}")
    data = js.get("data") or {}
    ids = {
        "objectId": js.get("objectId", ""),
        "encryptedId": data.get("encryptedId", ""),
        "resid": str(data.get("resid") or js.get("resid") or ""),
        "crc": data.get("crc") or js.get("crc") or "",
    }
    print("上传成功:", {k: (v[:16] + "…" if v else "") for k, v in ids.items()})

    base = {"courseId": course, "clazzId": clazz, "cpi": cpi, "chapterId": chapter, "type": "1"}

    trials = [
        ("A objectId", {"objectId": ids["objectId"]}),
        ("B encryptedId", {"objectId": ids["encryptedId"]}),
        ("C resid+crc", {"objectId": ids["resid"], "crc": ids["crc"]}),
        ("D type=2", {"objectId": ids["objectId"], "type": "2"}),
        ("E objectId+encryptedId", {"objectId": ids["objectId"], "encryptedId": ids["encryptedId"]}),
    ]

    for name, extra in trials:
        p = {**base, **extra}
        try:
            r = new_session(PC_UA).get(NEW, params=p, timeout=20)
            print(f"[{name}] pc-ua -> {r.status_code} {r.text[:160]}")
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] 异常 {exc}")

    # App UA 再试一遍主要组合
    for name, extra in trials[:2]:
        p = {**base, **extra}
        try:
            r = new_session(APP_UA).get(NEW, params=p, timeout=20)
            print(f"[{name}] app-ua -> {r.status_code} {r.text[:160]}")
        except Exception as exc:  # noqa: BLE001
            print(f"[{name}] app-ua 异常 {exc}")

    # 考试口径的 face-compare
    try:
        r = new_session(APP_UA).get(EXAM, params={
            "relationid": chapter, "courseId": course, "classId": clazz,
            "currentFaceId": ids["objectId"], "liveDetectionStatus": "1", "cpi": cpi,
        }, timeout=20)
        print(f"[F face-compare] -> {r.status_code} {r.text[:200]}")
    except Exception as exc:  # noqa: BLE001
        print("[F] 异常", exc)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
