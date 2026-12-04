import sys, time
sys.path.insert(0, r"R:\SuperStar")
from superstar.captcha import _fetch_image, recognize
from superstar.config import load
from superstar.http import ChaoxingSession
from superstar.login import Login
from superstar.logger import setup
cfg = load(r"R:\SuperStar\data\_lx.ini")
setup(cfg.storage.log_dir, "ERROR", cfg.runtime.color, 7)
s = ChaoxingSession(cfg); Login(s, cfg).run()
ok = 0
for i in range(4):
    img = _fetch_image(s, "https://mooc1.chaoxing.com/mycourse/studentstudy", tries=1)
    code = recognize(img) if img else ""
    ok += bool(code)
    print(f"[{i+1}] {len(img)}B -> {code!r}")
    time.sleep(0.5)
print("识别成功", ok, "/4")
