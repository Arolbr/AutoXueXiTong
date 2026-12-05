import json
import pathlib
import sys
import tempfile

sys.path.insert(0, r"R:\SuperStar")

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
print("=== 预请求后的 cookie ===", list(s.s.cookies.keys()))

try:
    ok = lg._fanyalogin()
    print("_fanyalogin 返回:", ok)
except Exception as exc:  # noqa: BLE001
    print("_fanyalogin 异常:", type(exc).__name__, exc)

print("=== 原始响应 ===")
print(json.dumps(lg.result, ensure_ascii=False)[:800])

print("=== cookie ===")
for k, v in s.s.cookies.items():
    print(" ", k, "=", str(v)[:40])
