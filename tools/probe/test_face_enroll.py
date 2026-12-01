"""按 flutter_chaoxing 的协议实现：
1) pan token
2) multipart 上传任意含脸照片 -> objectId
3) passport2-api /api/changefaceid?objectid=... 注册成账号人脸模板
"""
from __future__ import annotations

import json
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

uid = s.uid
try:
    fid = s.s.cookies.get("fid") or "1390"
except Exception:  # noqa: BLE001
    fid = "1390"
print(f"uid={uid} fid={fid}")

PHOTO = ROOT / "data" / "face.jpg"
if not PHOTO.exists():
    print(f"缺照片: {PHOTO}")
    print("放了照片再跑（任意含人脸的 jpg）")
    sys.exit(1)
print(f"照片: {PHOTO}  {PHOTO.stat().st_size/1024:.0f} KB")

# 1) pan token
TOKEN_URL = "https://pan-yz.chaoxing.com/api/token/uservalid"
try:
    r = s.get(TOKEN_URL, referer="https://pan-yz.chaoxing.com/")
    print(f"\ntoken -> {r.status_code}  {(r.text or '')[:200]}")
    token = ""
    try:
        js = r.json()
        token = js.get("_token") or js.get("token") or ""
    except ValueError:
        pass
    print("token:", token[:40] or "(空)")
except Exception as exc:  # noqa: BLE001
    print("token 请求失败:", exc)
    token = ""

# 2) 上传
UPLOAD = "https://pan-yz.chaoxing.com/upload"
files = {"file": ("face.jpg", PHOTO.read_bytes(), "image/jpeg")}
data = {"puid": uid, "_token": token} if token else {"puid": uid}
try:
    r = s.post(UPLOAD, data=data, files=files, referer="https://pan-yz.chaoxing.com/")
    print(f"\nupload -> {r.status_code}  {(r.text or '')[:300]}")
    oid = ""
    try:
        js = r.json()
        oid = str(js.get("objectId") or js.get("objectid") or "")
    except ValueError:
        pass
    print("objectId:", oid or "(空)")
except Exception as exc:  # noqa: BLE001
    print("上传失败:", exc)
    oid = ""

if not oid:
    print("\n没拿到 objectId，后续无法继续")
    sys.exit(1)

# 3) 注册人脸模板
CHANGE = "https://passport2-api.chaoxing.com/api/changefaceid"
r = s.get(CHANGE, params={"objectid": oid, "uid": uid, "fid": fid},
          referer="https://passport2.chaoxing.com/")
print(f"\nchangefaceid -> {r.status_code}  {(r.text or '')[:300]}")
try:
    print("  解析:", json.dumps(r.json(), ensure_ascii=False)[:200])
except ValueError:
    pass
