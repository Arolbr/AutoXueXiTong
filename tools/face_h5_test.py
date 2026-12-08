"""试验：用「手机 UA + 假摄像头」打开章节页，看能否走 H5 摄像头核验而不是"请用 App"。

用法：
    R:\\python\\python.exe -X utf8 tools\\face_h5_test.py <学习通账号> <courseId> <clazzId> <chapterId>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MYSQL = r"C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"
MOBILE_UA = ("Mozilla/5.0 (Linux; Android 13; MI 13) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")


def cookies_of(account: str) -> dict:
    env = dict(os.environ)
    env["MYSQL_PWD"] = env.get("MYSQL_PWD", "LBT2005428")
    out = subprocess.run(
        [MYSQL, "-u", "root", "-N", "--raw", "--default-character-set=utf8mb4", "-e",
         f"SELECT cx_cookies FROM superstar.app_user WHERE cx_username='{account}';"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return json.loads((out.stdout or "").strip())


def main() -> int:
    if len(sys.argv) < 5:
        print(__doc__)
        return 2
    account, course, clazz, chapter = sys.argv[1:5]
    cookies = cookies_of(account)

    from superstar.browser import VideoPlayer
    from superstar.config import Config

    cfg = Config()
    cfg.account.username = account
    cfg.storage.cookie_file = Path(r"R:\SuperStarWebService\data\cookies") / f"probe-{account}.json"
    cfg.storage.cookie_file.parent.mkdir(parents=True, exist_ok=True)
    cfg.storage.cookie_file.write_text(
        json.dumps({"_username": account, "cookies": cookies}, ensure_ascii=False), encoding="utf-8")

    player = VideoPlayer(cfg, cookies, port=9555, label="H5")
    try:
        player.start()
        player.set_mobile_ua(MOBILE_UA) if hasattr(player, "set_mobile_ua") else None
        # 用 API 拿到带 enc 的正确 URL
        from superstar.api import ChaoxingAPI, Chapter, Course
        from superstar.http import ChaoxingSession

        cfg2 = Config()
        cfg2.account.username = account
        sess = ChaoxingSession(cfg2)
        sess.s.cookies.update({k: v for k, v in cookies.items() if isinstance(v, str)})
        api2 = ChaoxingAPI(sess, cfg2)
        co = Course(course_id=course, clazz_id=clazz, title="probe")
        ch = Chapter(knowledge_id=chapter, title="probe")
        try:
            for c in api2.list_chapters(co):
                if c.knowledge_id == chapter:
                    ch = c
                    break
        except Exception as exc:  # noqa: BLE001
            print("章节解析失败:", exc)
        url = api2.study_url(co, ch)
        print("URL:", url[:180])
        player._navigate(url)
        import time

        time.sleep(6)
        txt = player._eval("document.body ? document.body.innerText.slice(0,600) : ''", 10) or ""
        has_gum = player._eval(
            "String(typeof navigator.mediaDevices !== 'undefined' && !!navigator.mediaDevices.getUserMedia)", 8)
        print("=== 页面文字（前 600）===")
        print(txt.replace("\n", " ")[:600])
        print("=== getUserMedia:", has_gum, "===")
        print("含『请使用学习通app』:", "请使用学习通app" in txt or "APP" in txt.upper())
        print("含『人脸』:", "人脸" in txt)
    finally:
        try:
            player.close()
        except Exception:  # noqa: BLE001
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
