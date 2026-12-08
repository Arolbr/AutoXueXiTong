"""人脸核验：直接用平台接口提交照片完成比对。

流程：
  1. GET  https://pan-yz.chaoxing.com/api/token/uservalid        → 拿云盘 _token
  2. POST https://pan-yz.chaoxing.com/upload                     → 传照片，得到 objectId
  3. GET  https://mooc1-api.chaoxing.com/mooc-ans/facephoto/clientfacecheckstatus
         ?courseId&clazzId&cpi&chapterId&objectId&type=1          → 提交核验

比"假摄像头"可靠：不依赖页面 DOM、不依赖按钮文案。
"""
from __future__ import annotations

import io
import random
from pathlib import Path
from typing import Any

from .logger import get

log = get("face")

API_TOKEN = "https://pan-yz.chaoxing.com/api/token/uservalid"
API_UPLOAD = "https://pan-yz.chaoxing.com/upload"
API_SUBMIT_NEW = "https://mooc1-api.chaoxing.com/mooc-ans/facephoto/clientfacecheckstatus"
API_SUBMIT_OLD = "https://mooc1-api.chaoxing.com/mooc-ans/knowledge/uploadInfo"


def _jitter_jpeg(path: Path) -> bytes | None:
    """轻微扰动像素，避免同一张图被重复提交识别。"""
    try:
        from PIL import Image
        import numpy as np

        im = Image.open(path).convert("RGB")
        arr = np.asarray(im).astype("int16")
        h, w, _ = arr.shape
        for _ in range(random.randint(0, 4)):
            y, x, c = random.randrange(h), random.randrange(w), random.randrange(3)
            arr[y, x, c] += random.randint(-2, 2)
        arr = np.clip(arr, 0, 255).astype("uint8")
        buf = io.BytesIO()
        Image.fromarray(arr).save(buf, format="JPEG", quality=92)
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        log.debug("图像扰动失败，直接原图: %s", exc)
        try:
            return path.read_bytes()
        except Exception:  # noqa: BLE001
            return None


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def _plain(api: Any):
    """独立的 requests 会话：复用 cookie，但不走代理、不带项目里的重试逻辑。

    直连、不重试、不读系统代理，最省事也最不容易卡住。
    """
    try:
        import requests
        from requests.cookies import RequestsCookieJar

        rs = requests.Session()
        rs.trust_env = False          # 忽略系统/环境变量代理
        src = _session_of(api)
        jar = RequestsCookieJar()
        try:
            for k, v in (src.s.cookies.items() if src is not None else []):
                try:
                    jar.set(k, v, domain=".chaoxing.com", path="/")
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass
        rs.cookies.update(jar)
        rs.headers.update({"User-Agent": UA, "Referer": "https://mooc1.chaoxing.com/"})
        return rs
    except Exception as exc:  # noqa: BLE001
        log.warning("构建独立会话失败: %s", exc)
        return None


def _session_of(api: Any):
    s = getattr(api, "s", None) or getattr(api, "session", None)
    return s


def _cookies_of(session: Any):
    """兼容两种会话：requests.Session（cookies 直接在对象上）与项目包装（在 .s 上）。"""
    try:
        jar = getattr(session, "s", None)
        if jar is not None and hasattr(jar, "cookies"):
            return jar.cookies
    except Exception:  # noqa: BLE001
        pass
    return getattr(session, "cookies", None)


def _puid(session: Any) -> str:
    jar = _cookies_of(session)
    if jar is None:
        return ""
    for name in ("_uid", "UID", "puid", "id"):
        try:
            v = jar.get(name)
            if v:
                return str(v)
        except Exception:  # noqa: BLE001
            pass
    # 某些 cookie jar 需要按域名取
    try:
        for item in jar:
            if getattr(item, "name", "") in ("_uid", "UID"):
                return str(item.value)
    except Exception:  # noqa: BLE001
        pass
    return ""


LAST_REASON = ""           # 最近一次失败原因（上层据此判断是否必须用 App）
_OBJECT_ID = ""          # 复用已上传的照片，避免重复上传
_OBJECT_TIME = 0.0
_COOLDOWN_UNTIL = 0.0        # 失败后冷却，避免每个视频都白等
_COOLDOWN_SEC = 600


def _in_cooldown() -> float:
    import time as _t
    left = _COOLDOWN_UNTIL - _t.time()
    return max(0.0, left)


def submit(api: Any, jpg_path: str | Path, ids: dict[str, str]) -> bool:
    """上传照片并提交人脸核验。ids 需要 courseId/clazzId/chapterId/cpi/objectId。"""
    import time as _t

    left = _in_cooldown()
    if left > 0:
        log.info("人脸接口提交冷却中（还剩 %d 秒），跳过", int(left))
        return False

    session = _plain(api)
    if session is None:
        log.warning("人脸接口提交跳过：拿不到 session")
        return False
    if not Path(jpg_path).exists():
        log.warning("人脸接口提交跳过：照片不存在 %s", jpg_path)
        return False

    try:
        log.info("人脸: 取云盘 token…")
        r = session.get(API_TOKEN, timeout=12)
        log.info("人脸: token 接口返回 %s (%.1fs) %s", r.status_code, 0.0, r.text[:120])
        token = (r.json() or {}).get("_token")
        if not token:
            log.warning("取云盘 token 失败: %s", r.text[:120])
            return False
    except Exception as exc:  # noqa: BLE001
        log.warning("取云盘 token 异常: %s", exc)
        globals()["_COOLDOWN_UNTIL"] = _t.time() + _COOLDOWN_SEC
        return False

    # 同一张照片 10 分钟内复用 objectId
    import time as _t0
    global _OBJECT_ID, _OBJECT_TIME
    object_id = _OBJECT_ID if (_t0.time() - _OBJECT_TIME < 600) else ""
    data = None if object_id else _jitter_jpeg(Path(jpg_path))
    if not object_id and not data:
        return False

    try:
        if not object_id:
            log.info("人脸: 上传照片（%d KB）…", max(1, len(data) // 1024))
        r = session.post(
            API_UPLOAD,
            params={"uploadtype": "face", "_token": token, "puid": _puid(session)},
            files={"file": ("face.jpg", data, "image/jpeg")},
            timeout=25,
        )
        js = r.json() or {}
        object_id = js.get("objectId") or object_id
        if not object_id:
            globals()["_COOLDOWN_UNTIL"] = _t.time() + _COOLDOWN_SEC
            log.warning("人脸上传失败: result=%s msg=%s 全文=%s",
                        js.get("result"), js.get("msg") or js.get("message"), str(js)[:200])
            return False
        _OBJECT_ID, _OBJECT_TIME = object_id, _t0.time()
        log.info("人脸上传成功 objectId=%s", object_id)
    except Exception as exc:  # noqa: BLE001
        log.warning("人脸上传异常: %s", exc)
        return False

    log.info("提交人脸参数: courseId=%s clazzId=%s cpi=%s chapterId=%s",
             ids.get("courseId", ""), ids.get("clazzId", ""),
             ids.get("cpi", ""), ids.get("chapterId", ""))
    params = {
        "courseId": ids.get("courseId", ""),
        "clazzId": ids.get("clazzId", ""),
        "cpi": ids.get("cpi", ""),
        "chapterId": ids.get("chapterId", ""),
        "objectId": object_id,
        "type": "1",
    }
    ok = False
    last_msg = ""
    try:
        r = session.get(API_SUBMIT_NEW, params=params, timeout=20)
        js = r.json() or {}
        ok = bool(js.get("status"))
        last_msg = str(js.get("msg") or "")
        log.info("人脸核验提交(新): status=%s msg=%s", js.get("status"), last_msg)
    except Exception as exc:  # noqa: BLE001
        log.debug("新接口失败: %s", exc)

    if not ok:
        try:
            r = session.post(API_SUBMIT_OLD, data={
                "clazzId": ids.get("clazzId", ""),
                "courseId": ids.get("courseId", ""),
                "knowledgeId": ids.get("chapterId", ""),
                "uuid": "",
                "qrcEnc": "",
                "objectId": object_id,
            }, timeout=20)
            js = r.json() or {}
            ok = bool(js.get("status"))
            if not js.get("status"):
                last_msg = str(js.get("msg") or last_msg)
            log.info("人脸核验提交(旧): status=%s msg=%s", js.get("status"), js.get("msg", ""))
        except Exception as exc:  # noqa: BLE001
            log.debug("旧接口失败: %s", exc)

    globals()["LAST_REASON"] = "" if ok else last_msg[:120]
    if ok:
        globals()["_COOLDOWN_UNTIL"] = 0.0
    else:
        globals()["_COOLDOWN_UNTIL"] = _t.time() + _COOLDOWN_SEC
    return ok
