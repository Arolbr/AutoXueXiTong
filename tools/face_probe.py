"""人脸核验探针：把每一步的完整返回打出来，并检查学习通页面是否已解除核验。

用法（在项目根目录）：
    R:\\python\\python.exe -X utf8 tools\\face_probe.py <学习通账号> [courseId] [clazzId] [cpi] [chapterId] [objectId]

不带参数时，只做「取 token → 上传照片」两步，验证账号与照片是否可用。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests

from superstar.config import Config

MYSQL = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

TOKEN = "https://pan-yz.chaoxing.com/api/token/uservalid"
UPLOAD = "https://pan-yz.chaoxing.com/upload"
NEW = "https://mooc1-api.chaoxing.com/mooc-ans/facephoto/clientfacecheckstatus"
OLD = "https://mooc1-api.chaoxing.com/mooc-ans/knowledge/uploadInfo"


def db_cookies(account: str) -> dict:
    env = dict(os.environ)
    env["MYSQL_PWD"] = env.get("MYSQL_PWD", "LBT2005428")
    out = subprocess.run(
        [MYSQL, "-u", "root", "-N", "--raw", "--default-character-set=utf8mb4", "-e",
         f"SELECT cx_cookies FROM superstar.app_user WHERE cx_username='{account}';"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    raw = (out.stdout or "").strip()
    if not raw:
        raise SystemExit(f"数据库里没有 {account} 的 cookie")
    try:
        return json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"cookie 不是合法 JSON（{exc}）；长度={len(raw)} 尾部={raw[-60:]}")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    account = sys.argv[1]
    ids = {
        "courseId": sys.argv[2] if len(sys.argv) > 2 else "",
        "clazzId": sys.argv[3] if len(sys.argv) > 3 else "",
        "cpi": sys.argv[4] if len(sys.argv) > 4 else "",
        "chapterId": sys.argv[5] if len(sys.argv) > 5 else "",
        "objectId": sys.argv[6] if len(sys.argv) > 6 else "",
    }

    cookies = db_cookies(account)
    s = requests.Session()
    s.trust_env = False
    s.cookies.update({k: v for k, v in cookies.items() if isinstance(v, str)})
    s.headers.update({"User-Agent": UA, "Referer": "https://mooc1.chaoxing.com/"})
    puid = cookies.get("_uid") or cookies.get("UID") or ""
    print(f"账号={account} puid={puid} cookie键={len(cookies)}")

    r = s.get(TOKEN, timeout=12)
    print("[1] token:", r.status_code, r.text[:160])

    jpg = Path(Config().storage.data_dir).parent / "data" / "face" / f"{account.replace('-', '_')}.jpg"
    alt = Path(r"R:\SuperStarWebService\data\face") / f"{account}.jpg"
    img = jpg if jpg.exists() else alt
    if not img.exists():
        print(f"找不到照片：{jpg} / {alt}")
        return 1
    print(f"[2] 照片: {img} ({img.stat().st_size // 1024} KB)")

    tok = json.loads(r.text or "{}").get("_token", "")
    r = s.post(UPLOAD, params={"uploadtype": "face", "_token": tok, "puid": puid},
               files={"file": ("face.jpg", img.read_bytes(), "image/jpeg")}, timeout=30)
    print("[3] 上传:", r.status_code, r.text[:300])
    js = json.loads(r.text or "{}")
    object_id = js.get("objectId", "")
    print("     objectId =", object_id)
    print("     previewUrl =", (js.get("data") or {}).get("previewUrl", ""))

    if not ids["courseId"]:
        print("\n只做了 token + 上传。若要验证提交，请带上 courseId clazzId cpi chapterId [objectId]")
        return 0

    rid = ids["objectId"] or object_id
    p = {"courseId": ids["courseId"], "clazzId": ids["clazzId"], "cpi": ids["cpi"],
         "chapterId": ids["chapterId"], "objectId": rid, "type": "1"}
    r = s.get(NEW, params=p, timeout=20)
    print("[4] 提交(新):", r.status_code, r.text[:300])

    r2 = s.post(OLD, data={"clazzId": ids["clazzId"], "courseId": ids["courseId"],
                           "knowledgeId": ids["chapterId"], "uuid": "", "qrcEnc": "",
                           "objectId": rid}, timeout=20)
    print("[5] 提交(旧):", r2.status_code, r2.text[:300])

    # 关键验证：拉一次课程页面，看看还有没有人脸遮罩标记
    url = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={ids['chapterId']}"
           f"&courseId={ids['courseId']}&clazzid={ids['clazzId']}&enc=")
    r3 = s.get(url, timeout=20)
    page = r3.text or ""
    marks = ["chapterVideoFaceMaskDiv", "faceMask", "人脸核验", "实人认证", "请使用学习通app"]
    hit = [m for m in marks if m in page]
    print(f"[6] 章节页: {r3.status_code} 长度={len(page)} 命中标记={hit or '无（可能已解除）'}")

    # [7] 读这节课的任务点快照（marg），看是否还带人脸标记
    try:
        from superstar.api import Chapter as _Ch
        from superstar.api import ChaoxingAPI as _API
        from superstar.api import Course as _Co
        from superstar.config import Config as _Cfg
        from superstar.http import ChaoxingSession as _Sess

        cfg = _Cfg()
        cfg.account.username = account
        sess = _Sess(cfg)
        sess.s.cookies.update({k: v for k, v in cookies.items() if isinstance(v, str)})
        api = _API(sess, cfg)
        co = _Co(course_id=ids["courseId"], clazz_id=ids["clazzId"],
                 title="probe", cpi=ids["cpi"])
        ch = _Ch(knowledge_id=ids["chapterId"], title="probe")
        marg = api.load_marg(co, ch) or {}
        txt = json.dumps(marg, ensure_ascii=False)
        flags = [w for w in ("faceCheck", "facecheck", "isFace", "人脸") if w in txt]
        print(f"[7] marg: 键={list(marg)[:8]} 长度={len(txt)} 人脸字样={flags or '无'}")
    except Exception as exc:  # noqa: BLE001
        print("[7] marg 失败:", exc)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
