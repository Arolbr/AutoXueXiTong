import json
import pathlib
import sys
import tempfile

sys.path.insert(0, r"R:\SuperStar")

from superstar import endpoints as ep
from superstar.config import load
from superstar.http import ChaoxingSession
from superstar.login import Login

cfg = load(None)
cfg.account.username = "14708779031"
cfg.account.password = "LBT2005428"
cfg.account.captcha_mode = "none"
cfg.storage.cookie_file = pathlib.Path(tempfile.mkdtemp()) / "c.json"

s = ChaoxingSession(cfg)
lg = Login(s, cfg)
lg._prime()
print("fanyalogin:", lg._fanyalogin())

print("session.uid:", repr(getattr(s, "uid", "")))

try:
    ok = lg._verify()
    print("_verify:", ok)
except Exception as exc:  # noqa: BLE001
    print("_verify 异常:", type(exc).__name__, exc)

# 直接看用户信息接口返回什么
try:
    r = s.get(ep.USER_INFO, params={"t": 1})
    print("USER_INFO:", r.status_code, (r.text or "")[:300])
except Exception as exc:  # noqa: BLE001
    print("USER_INFO 异常:", exc)

# 再看"我"的课程列表接口
try:
    from superstar.api import ChaoxingAPI

    api = ChaoxingAPI(s, cfg)
    cs = api.list_courses()
    print("课程数:", len(cs))
    for c in cs[:5]:
        print("  -", c.title, c.key)
except Exception as exc:  # noqa: BLE001
    print("list_courses 异常:", type(exc).__name__, exc)
