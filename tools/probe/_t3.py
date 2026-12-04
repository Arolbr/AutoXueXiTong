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
img = _fetch_image(s, "https://mooc1.chaoxing.com/mycourse/studentstudy", tries=1)
print("拿到图:", len(img), "字节 | 头部:", img[:4])
code = recognize(img) if img else ""
print("ddddocr 识别:", repr(code))
